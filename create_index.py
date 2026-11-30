"""Embed document chunks and save them locally. Run: python create_index.py [--rebuild]"""

import argparse
import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from openai import APIError, OpenAI
from qdrant_client import QdrantClient, models

from chunk_text import chunk_documents
from read_pdf import read_documents

EMBEDDING_MODEL = "text-embedding-3-small"
VECTOR_SIZE = 1536
DATABASE_PATH = Path(__file__).parent / "storage"
COLLECTION_NAME = "knowledge_base"
PROFESSIONAL_PROFILE_PATH = Path(__file__).with_name("professional_profile.md")


def read_index_documents():
    """Index the knowledge folder plus the current owner-confirmed profile."""
    profile = PROFESSIONAL_PROFILE_PATH.read_text(encoding="utf-8-sig").strip()
    if not profile:
        raise ValueError("professional_profile.md is empty.")
    documents = [document for document in read_documents()
                 if document["source"] != PROFESSIONAL_PROFILE_PATH.name]
    documents.append({"text": profile, "source": PROFESSIONAL_PROFILE_PATH.name,
                      "page": None, "scope": "professional"})
    return documents


def get_database_path():
    """Use the last completed index, or the original storage layout."""
    active_index = DATABASE_PATH / "active_index.txt"
    if active_index.exists():
        return DATABASE_PATH / active_index.read_text(encoding="utf-8").strip()
    return DATABASE_PATH


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create the local document index.")
    parser.add_argument("--rebuild", action="store_true", help="Re-embed the current documents.")
    args = parser.parse_args(argv)
    load_dotenv(Path(__file__).with_name(".env"))

    database_path = get_database_path()
    if database_path.exists() and not args.rebuild:
        with closing(QdrantClient(path=str(database_path))) as database:
            if database.collection_exists(COLLECTION_NAME) and database.count(COLLECTION_NAME).count > 0:
                print(f"An index already exists in {database_path}. Skipping embedding.")
                print("Use --rebuild after changing your documents or knowledge-base folder.")
                return 0

    chunks = chunk_documents(read_index_documents())
    if not chunks:
        print("No text chunks to index.")
        return 0
    if not os.getenv("OPENAI_API_KEY", "").strip():
        print("Add your OPENAI_API_KEY to .env, then run this script again.")
        return 1

    # Embeddings turn each chunk's text into a vector of numbers.
    points = []
    print(f"Creating embeddings for {len(chunks)} chunks using {EMBEDDING_MODEL}...")
    try:
        with OpenAI(timeout=60, max_retries=1) as client:
            for start in range(0, len(chunks), 64):
                batch = chunks[start:start + 64]
                response = client.embeddings.create(
                    model=EMBEDDING_MODEL,
                    input=[chunk["text"] for chunk in batch],
                    dimensions=VECTOR_SIZE,
                )
                vectors = sorted(response.data, key=lambda item: item.index)
                for chunk, vector in zip(batch, vectors, strict=True):
                    points.append(models.PointStruct(
                        id=chunk["chunk"],
                        vector=vector.embedding,
                        payload={**chunk, "embedding_model": EMBEDDING_MODEL},
                    ))
    except APIError as error:
        print(f"Embedding request failed ({type(error).__name__}). Check key, billing or connection.")
        return 1

    # Build separately so a failed save cannot damage the current index.
    index_name = f"index_{uuid4().hex}"
    new_database_path = DATABASE_PATH / index_name
    with closing(QdrantClient(path=str(new_database_path))) as database:
        database.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE),
        )
        database.upsert(collection_name=COLLECTION_NAME, points=points, wait=True)
        if database.count(COLLECTION_NAME).count != len(points):
            raise RuntimeError("Index save is incomplete. The previous index is unchanged.")

    # Switch only after closing the completed database. Older indexes remain as backups.
    pending = DATABASE_PATH / f".active_{uuid4().hex}.tmp"
    pending.write_text(index_name, encoding="utf-8")
    pending.replace(DATABASE_PATH / "active_index.txt")
    print(f"Saved {len(points)} chunks with their text, filenames and page numbers.")
    print(f"Local database: {new_database_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
