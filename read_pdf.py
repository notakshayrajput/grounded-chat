"""Read PDF, Markdown and text files from knowledge-base. Run: python read_pdf.py"""

import os
from pathlib import Path

from dotenv import load_dotenv

from pypdf import PdfReader
from pypdf.errors import PdfReadError

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

# Relative folder paths are resolved from the project, not the terminal's directory.
KNOWLEDGE_BASE = Path(os.getenv("KNOWLEDGE_BASE_PATH") or "knowledge-base").expanduser()
if not KNOWLEDGE_BASE.is_absolute():
    KNOWLEDGE_BASE = PROJECT_ROOT / KNOWLEDGE_BASE
SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt"}


def read_documents(folder=KNOWLEDGE_BASE):
    """Return text with its filename and PDF page number (None for .md/.txt)."""
    files = sorted(
        path for path in folder.glob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if not files:
        print(f"No documents found. Add PDF, .md or .txt files to: {folder}")
        return []

    documents = []
    for file_path in files:
        # Personal notes are opt-in at retrieval time, based on the filename.
        scope = "personal" if file_path.name.lower().endswith(".personal.md") else "professional"
        try:
            if file_path.suffix.lower() in {".md", ".txt"}:
                text = file_path.read_text(encoding="utf-8-sig").strip()
                if text:
                    documents.append({"text": text, "source": file_path.name, "page": None, "scope": scope})
                else:
                    print(f"{file_path.name}: This file is empty.")
                continue

            reader = PdfReader(file_path)
            if reader.is_encrypted:
                print(f"{file_path.name}: Encrypted PDF. Use an unencrypted copy.")
                continue

            for page_number, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                if text:
                    documents.append({
                        "text": text, "source": file_path.name, "page": page_number, "scope": scope
                    })
                else:
                    print(f"{file_path.name}, page {page_number}: No text found. It may need OCR.")
        except UnicodeError:
            print(f"{file_path.name}: Could not decode text. Please save it as UTF-8.")
        except (OSError, PdfReadError) as error:
            print(f"{file_path.name}: Could not read file ({type(error).__name__}).")

    return documents


def main():
    for document in read_documents():
        print(f"\n=== {document['source']} ===")
        if document["page"] is not None:
            print(f"--- Page {document['page']} ---")
        print(document["text"])


if __name__ == "__main__":
    main()
