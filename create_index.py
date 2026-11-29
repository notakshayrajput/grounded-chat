"""Embed document chunks and save them locally. Run: python create_index.py"""

import os
from contextlib import closing
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI
from qdrant_client import QdrantClient, models

from chunk_text import chunk_documents
from read_pdf import read_documents

EMBEDDING_MODEL = "text-embedding-3-small"
VECTOR_SIZE = 1536
DATABASE_PATH = Path(__file__).parent / "storage"
COLLECTION_NAME = "knowledge_base"


def main():
    load_dotenv(Path(__file__).with_name(".env"))

    with closing(QdrantClient(path=str(DATABASE_PATH))) as database:
        if database.collection_exists(COLLECTION_NAME):
            if database.count(COLLECTION_NAME).count > 0:
                print(f"An index already exists in {DATABASE_PATH}. Skipping embedding.")
                return 0

        chunks = chunk_documents(read_documents())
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

        # Create the collection only after every embedding request succeeds.
        if not database.collection_exists(COLLECTION_NAME):
            database.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE),
            )
        database.upsert(collection_name=COLLECTION_NAME, points=points, wait=True)
        print(f"Saved {len(points)} chunks with their text, filenames and page numbers.")
        print(f"Local database: {DATABASE_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
