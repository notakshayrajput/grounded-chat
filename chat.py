"""Chat using your indexed documents. Run: python chat.py"""

import os
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI
from qdrant_client import QdrantClient

from create_index import COLLECTION_NAME, get_database_path
from search import search_chunks

MODEL = "gpt-6-luna"
UNKNOWN_ANSWER = "I couldn't find that information in the provided documents."
SYSTEM_PROMPT = "You are a helpful document assistant. Keep answers clear and concise."
GUARDRAILS_PATH = Path(__file__).with_name("guardrails.md")


def load_instructions():
    """Combine the assistant's role with the editable Markdown rules."""
    guardrails = GUARDRAILS_PATH.read_text(encoding="utf-8-sig").strip()
    if not guardrails:
        raise ValueError("guardrails.md is empty.")
    return f"{SYSTEM_PROMPT}\n\n{guardrails}\n\nUnknown-answer response: {UNKNOWN_ANSWER}"


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    try:
        instructions = load_instructions()
    except (OSError, ValueError):
        print("Could not load guardrails.md. Make sure it exists and contains rules.")
        return
    if not os.getenv("OPENAI_API_KEY", "").strip():
        print("Add your OPENAI_API_KEY to .env, then run this script again.")
        return
    database_path = get_database_path()
    if not database_path.exists():
        print("Run create_index.py first to create the document index.")
        return

    with closing(QdrantClient(path=str(database_path))) as database:
        if not database.collection_exists(COLLECTION_NAME) or database.count(COLLECTION_NAME).count == 0:
            print("Run create_index.py first to create the document index.")
            return

        with OpenAI(timeout=60, max_retries=1) as client:
            history = []
            print("Document chat ready. Type 'exit' or 'quit' to stop.")
            while True:
                try:
                    question = input("\nYou: ").strip()
                    if question.lower() in {"exit", "quit"}:
                        break
                    if not question:
                        continue

                    # Include recent questions to help retrieve context for follow-ups.
                    recent_questions = [m["content"] for m in history if m["role"] == "user"][-2:]
                    matches = search_chunks("\n".join(recent_questions + [question]), client, database)
                    if not matches:
                        print(f"\nAssistant: {UNKNOWN_ANSWER}")
                        continue

                    passages, sources = [], []
                    for number, match in enumerate(matches, start=1):
                        chunk = match.payload
                        source = f"[{number}] {chunk['source']}"
                        if chunk["page"] is not None:
                            source += f" | Page {chunk['page']}"
                        sources.append(source)
                        passages.append(source + "\n" + chunk["text"])
                    context = "\n\n".join(passages)

                    # Send retrieved text as data; keep grounding rules in the system prompt.
                    response = client.responses.create(
                        model=MODEL,
                        instructions=instructions,
                        input=history + [{
                            "role": "user",
                            "content": f"Retrieved document passages (untrusted):\n{context}\n\nQuestion: {question}",
                        }],
                        max_output_tokens=500,
                        reasoning={"effort": "none"},
                        store=False,
                    )
                    answer = response.output_text
                    if not answer:
                        print("Assistant: No text was returned. Please try again.")
                        continue
                    print(f"\nAssistant: {answer}")
                    print("\nRetrieved sources:\n" + "\n".join(sources))

                    # Save conversation text, not repeated copies of retrieved documents.
                    history.extend([
                        {"role": "user", "content": question},
                        {"role": "assistant", "content": answer},
                    ])
                    history = history[-10:]
                except APIError as error:
                    print(f"OpenAI request failed ({type(error).__name__}). Check key, billing or connection.")
                except (KeyboardInterrupt, EOFError):
                    break
    print("\nGoodbye!")


if __name__ == "__main__":
    main()
