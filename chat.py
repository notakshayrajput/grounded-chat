"""Chat using your indexed documents. Run: python chat.py"""

import calendar
import os
import re
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI
from qdrant_client import QdrantClient

from create_index import COLLECTION_NAME, get_database_path
from search import search_chunks

MODEL = "gpt-6-luna"
UNKNOWN_ANSWER = "I couldn't find that information in the provided documents."
SYSTEM_PROMPT = """You are Ask Akshay, Akshay Rajput's professional and approachable portfolio assistant.
Speak about Akshay in the third person, using his name or he/his. Never pretend to be Akshay
or claim his work as your own. Use I only for your own assistant capabilities.
For recruiter questions, answer the direct question first, then add one or two relevant,
documented details that help the recruiter understand his experience. Usually use two to
four sentences, unless the visitor asks for a shorter answer. Avoid hype and unrelated facts.
For a tenure question, include BOTH: (1) the approximate years/months, start month/year,
and as-of month/year; (2) one or two sentences describing his documented role or work at
that employer, if the passages provide it. Do not stop after giving dates or replace the
work summary with another date explanation. "Approximately" is enough for month-level
precision; discuss the missing exact start day only if asked. Do not infer project or
technology duration from employer tenure.
If information is missing, follow the guardrails' fallback rule without adding filler.
When asked who you are, introduce yourself as Akshay's portfolio assistant.
"""
GUARDRAILS_PATH = Path(__file__).with_name("guardrails.md")


def load_instructions():
    """Combine the assistant's role with the editable Markdown rules."""
    guardrails = GUARDRAILS_PATH.read_text(encoding="utf-8-sig").strip()
    if not guardrails:
        raise ValueError("guardrails.md is empty.")
    return f"{SYSTEM_PROMPT}\n\n{guardrails}\n\nUnknown-answer response: {UNKNOWN_ANSWER}"


def date_context(passages, today=None):
    """Compute ongoing tenure and age from retrieved dates, using India time."""
    today = today or datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    notes = [f"Current date: {today.isoformat()} (Asia/Calcutta)."]
    months = {name.lower(): number for number in range(1, 13)
              for name in (calendar.month_name[number], calendar.month_abbr[number])}
    months["sept"] = 9
    names = "|".join(re.escape(name) for name in months)
    pattern = rf"\b({names})\.?\s+(\d{{4}})\s*[-–—]\s*(?:present|current|now)\b"
    for number, passage in enumerate(passages, 1):
        for value in re.findall(r"\bDate of birth:\s*(\d{4}-\d{2}-\d{2})\b", passage, flags=re.I):
            try:
                birthday = date.fromisoformat(value)
            except ValueError:
                continue
            age = today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))
            if age >= 0:
                notes.append(f"Passage [{number}], date of birth {value}: {age} years old as of {today.isoformat()}.")
        for month, year in re.findall(pattern, passage, flags=re.I):
            elapsed = (today.year - int(year)) * 12 + today.month - months[month.lower()]
            if elapsed < 0:
                continue
            years, remaining = divmod(elapsed, 12)
            years_label = "year" if years == 1 else "years"
            months_label = "month" if remaining == 1 else "months"
            notes.append(
                f"Passage [{number}], {month} {year} to Present: approximately "
                f"{years} {years_label} and {remaining} {months_label} as of {today:%B %Y}."
            )
    return "\n".join(notes)


def ask(question, history, client, database, instructions):
    """Answer one question; all conversation history belongs to the caller."""
    history = history[-10:]
    recent_questions = [m["content"] for m in history if m["role"] == "user"][-2:]
    matches = search_chunks(
        "\n".join(recent_questions + [question]), client, database,
        current_question=question,
        previous_question=recent_questions[-1] if recent_questions else "",
    )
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
    dates = date_context([match.payload["text"] for match in matches])

    response = client.responses.create(
        model=MODEL,
        instructions=instructions + "\n\nApplication-provided dates and calculations:\n" + dates,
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
            print("Ask Akshay ready. Type 'exit' or 'quit' to stop.")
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
