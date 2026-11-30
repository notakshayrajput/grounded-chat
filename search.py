"""Find document chunks for a question. Run: python search.py"""

import os
import re
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI
from qdrant_client import QdrantClient, models

from create_index import COLLECTION_NAME, EMBEDDING_MODEL, VECTOR_SIZE, get_database_path


# Keep the default professional. Only named personal topics unlock personal notes.
PERSONAL_TOPICS = re.compile(
    r"\b(?:hobb(?:y|ies)|personal(?: life| interests| background)?|personality|as a person|light[- ]?hearted|"
    r"age|how old|dob|birthday|birth(?:day| date)?|date of birth|born|"
    r"free time|spare time|outside (?:of )?work|beyond work|for fun|like to do|enjoy doing|"
    r"morning walks?|drawing|sketching|gym|fitness|workouts?|cooking|cooks?|"
    r"candles?|candle making|books?|reading|sci[- ]?fi|spiritual|"
    r"bikes?|motorcycles?|motorcycling|travel(?:s|led|ed|ing|ling)?|trips?|"
    r"trek(?:s|king)?|mountains?|beaches|vacations?|relocat(?:e|es|ing|ion)|"
    r"willing to move|open to moving|delhi|vizag|manali|kasol|goa|andaman|nicobar|kashmir|mcleod\s*ganj|triund|"
    r"gta|red dead|last of us|far\s*cry|hitman|god of war|crimson desert|"
    r"hyperion|project hail mary|siddhartha|silent patient|monk who sold his ferrari)\b",
    re.I,
)
PERSONAL_FOLLOWUP = re.compile(
    r"(?:tell me more(?: about (?:that|those|them))?|what else|which ones?|"
    r"why|how often|and you|anything else|more details|can you elaborate)", re.I,
)


def personal_context_requested(question, previous_question=""):
    """Resolve an explicit personal topic, or a short follow-up to that topic."""
    if PERSONAL_TOPICS.search(question):
        return True
    if (re.search(r"\b(?:games?|gaming)\b", question, re.I)
            and re.search(r"\b(?:play(?:s|ing)?|favou?rites?|enjoys?|likes?|loves?)\b", question, re.I)):
        return True
    if previous_question and PERSONAL_FOLLOWUP.fullmatch(question.strip(" .?!")):
        return personal_context_requested(previous_question)
    return False


def search_chunks(question, client, database, *, current_question=None, previous_question=""):
    """Retrieve three chunks, excluding personal notes unless the visitor asks."""
    # The combined embedding query can contain old hobbies. It must not grant access.
    current_question = question if current_question is None else current_question
    query_filter = None
    if not personal_context_requested(current_question, previous_question):
        query_filter = models.Filter(must_not=[models.FieldCondition(
            key="scope", match=models.MatchValue(value="personal"),
        )])
    response = client.embeddings.create(
        model=EMBEDDING_MODEL, input=question, dimensions=VECTOR_SIZE,
    )
    return database.query_points(
        collection_name=COLLECTION_NAME,
        query=response.data[0].embedding,
        query_filter=query_filter,
        limit=3,
        with_payload=True,
    ).points


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    if not os.getenv("OPENAI_API_KEY", "").strip():
        print("Add your OPENAI_API_KEY to .env first.")
        return 1
    database_path = get_database_path()
    if not database_path.exists():
        print("Run create_index.py first to create the document index.")
        return 1

    with closing(QdrantClient(path=str(database_path))) as database:
        if not database.collection_exists(COLLECTION_NAME):
            print("Run create_index.py first to create the document index.")
            return 1

        try:
            question = input("Your question: ").strip()
            if not question:
                return 0
            with OpenAI(timeout=60, max_retries=1) as client:
                matches = search_chunks(question, client, database)
        except APIError as error:
            print(f"Search failed ({type(error).__name__}). Check key, billing or connection.")
            return 1
        except (KeyboardInterrupt, EOFError):
            return 0

        for number, match in enumerate(matches, start=1):
            chunk = match.payload
            location = chunk["source"]
            if chunk["page"] is not None:
                location += f" | Page {chunk['page']}"
            print(f"\n--- Match {number} | {location} | Similarity: {match.score:.3f} ---")
            print(chunk["text"])
        if not matches:
            print("No matching chunks found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
