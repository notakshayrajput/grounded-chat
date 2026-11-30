"""Stateless document-chat API. Run: python -m uvicorn api:app --workers 1"""

import os
from collections import deque
from contextlib import asynccontextmanager, closing
from hmac import compare_digest
from math import ceil
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from openai import APIError, OpenAI
from pydantic import BaseModel, ConfigDict, Field, model_validator

from chat import ask, load_instructions
from create_index import COLLECTION_NAME, get_database_path
from vector_store import DATABASE_ERRORS, is_azure, open_database


class HistoryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=2000)
    history: list[HistoryMessage] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def limit_history(self):
        if sum(len(item.content) for item in self.history) > 12000:
            raise ValueError("History must contain at most 12000 characters in total.")
        return self


class Source(BaseModel):
    id: int
    source: str
    page: int | None


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]


@asynccontextmanager
async def lifespan(app):
    instructions = load_instructions()
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise RuntimeError("Set OPENAI_API_KEY in .env before starting the API.")
    if is_azure() and not os.getenv("API_ACCESS_KEY", "").strip():
        raise RuntimeError("Set a nonempty API_ACCESS_KEY before starting the Azure API.")
    try:
        limit = int(os.getenv("API_REQUESTS_PER_MINUTE") or "20")
    except ValueError:
        raise RuntimeError("API_REQUESTS_PER_MINUTE must be a positive integer.") from None
    if limit < 1:
        raise RuntimeError("API_REQUESTS_PER_MINUTE must be a positive integer.")

    # Local development retains one database owner; Azure shares the remote index.
    with closing(open_database(local_path=get_database_path(), http_threads=True)) as database:
        if not database.collection_exists(COLLECTION_NAME) or database.count(COLLECTION_NAME).count == 0:
            raise RuntimeError("Run create_index.py before starting the API.")
        with OpenAI(timeout=60, max_retries=1) as client:
            app.state.database = database
            app.state.client = client
            app.state.instructions = instructions
            app.state.lock = Lock()
            app.state.access_key = os.getenv("API_ACCESS_KEY", "").strip()
            app.state.request_limit = limit
            app.state.request_times = deque()
            yield


def create_app():
    load_dotenv(Path(__file__).with_name(".env"))
    app = FastAPI(title="Grounded Chat API", lifespan=lifespan)
    origins = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins,
                           allow_methods=["GET", "POST"],
                           allow_headers=["Content-Type", "Authorization"])

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/chat", response_model=ChatResponse)
    def post_chat(body: ChatRequest, request: Request, authorization: str | None = Header(default=None)):
        state = request.app.state
        if state.access_key and not compare_digest(
            (authorization or "").encode(), f"Bearer {state.access_key}".encode()
        ):
            raise HTTPException(401, "Invalid API access key.", headers={"WWW-Authenticate": "Bearer"})
        with state.lock:
            now = monotonic()
            while state.request_times and now - state.request_times[0] >= 60:
                state.request_times.popleft()
            if len(state.request_times) >= state.request_limit:
                retry = max(1, ceil(60 - (now - state.request_times[0])))
                raise HTTPException(429, "Request limit reached. Try again later.",
                                    headers={"Retry-After": str(retry)})
            state.request_times.append(now)
            history = [message.model_dump() for message in body.history]
            try:
                return ask(body.message, history, state.client, state.database, state.instructions)
            except (APIError, RuntimeError, *DATABASE_ERRORS):
                raise HTTPException(502, "The chat service could not produce an answer. Try again later.") from None

    return app


app = create_app()
