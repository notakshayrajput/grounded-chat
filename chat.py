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


def ask(question, history, client, database, instructions):
    """Answer one question; all conversation history belongs to the caller."""
    history = history[-10:]
    recent_questions = [m["content"] for m in history if m["role"] == "user"][-2:]
    matches = search_chunks("\n".join(recent_questions + [question]), client, database)
    if not matches:
        return {"answer": UNKNOWN_ANSWER, "sources": []}

    passages, sources = [], []
    for number, match in enumerate(matches, start=1):
        chunk = match.payload
        source = {"id": number, "source": chunk["source"], "page": chunk["page"]}
        sources.append(source)
        label = f"[{number}] {source['source']}"
        if source["page"] is not None:
            label += f" | Page {source['page']}"
        passages.append(label + "\n" + chunk["text"])
    context = "\n\n".join(passages)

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
    if not response.output_text:
        raise RuntimeError("The answer model returned no text.")
    return {"answer": response.output_text, "sources": sources}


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

                    result = ask(question, history, client, database, instructions)
                    answer = result["answer"]
                    print(f"\nAssistant: {answer}")
                    if not result["sources"]:
                        continue
                    print("\nRetrieved sources:")
                    for source in result["sources"]:
                        label = f"[{source['id']}] {source['source']}"
                        if source["page"] is not None:
                            label += f" | Page {source['page']}"
                        print(label)

                    # Save conversation text, not repeated copies of retrieved documents.
                    history.extend([
                        {"role": "user", "content": question},
                        {"role": "assistant", "content": answer},
                    ])
                    history = history[-10:]
                except APIError as error:
                    print(f"OpenAI request failed ({type(error).__name__}). Check key, billing or connection.")
                except RuntimeError:
                    print("Assistant: No text was returned. Please try again.")
                except (KeyboardInterrupt, EOFError):
                    break
    print("\nGoodbye!")


if __name__ == "__main__":
    main()
