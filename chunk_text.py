"""Split documents into overlapping chunks. Run: python chunk_text.py"""

from read_pdf import read_documents

# These sizes are characters, not tokens.
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200


def chunk_documents(documents, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Split each document/page separately, keeping its source metadata."""
    if chunk_size <= 0 or not 0 <= overlap < chunk_size:
        raise ValueError("Use a positive chunk_size and an overlap smaller than chunk_size.")

    chunks = []
    for document in documents:
        text = document["text"]
        for start in range(0, len(text), chunk_size - overlap):
            end = min(start + chunk_size, len(text))
            chunks.append({
                **document,
                "text": text[start:end],
                "chunk": len(chunks) + 1,
            })
            if end == len(text):
                break

    return chunks


def main():
    documents = read_documents()
    chunks = chunk_documents(documents)
    print(f"Created {len(chunks)} chunks from {len(documents)} document/page entries.")
    print(f"Chunk size: {CHUNK_SIZE} characters | Overlap: {CHUNK_OVERLAP} characters")

    # Preview the first three chunks so we can inspect the split before embedding.
    for chunk in chunks[:3]:
        location = chunk["source"]
        if chunk["page"] is not None:
            location += f" | Page {chunk['page']}"
        print(f"\n--- Chunk {chunk['chunk']} | {location} | {len(chunk['text'])} characters ---")
        print(chunk["text"])


if __name__ == "__main__":
    main()
