"""Find document chunks for a question. Run: python search.py"""

import os
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI
from qdrant_client import QdrantClient

from create_index import COLLECTION_NAME, EMBEDDING_MODEL, VECTOR_SIZE, get_database_path


def search_chunks(question, client, database):
    """Embed a question and retrieve the three closest document chunks."""
    response = client.embeddings.create(
        model=EMBEDDING_MODEL, input=question, dimensions=VECTOR_SIZE,
    )
    return database.query_points(
        collection_name=COLLECTION_NAME,
        query=response.data[0].embedding,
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
