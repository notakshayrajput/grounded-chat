"""Print PDF, Markdown and text files from knowledge-base. Run: python read_pdf.py"""

from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

KNOWLEDGE_BASE = Path(__file__).parent / "knowledge-base"
SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt"}


def main():
    files = sorted(
        path for path in KNOWLEDGE_BASE.glob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if not files:
        print(f"No documents found. Add PDF, .md or .txt files to: {KNOWLEDGE_BASE}")
        return

    for file_path in files:
        print(f"\n=== {file_path.name} ===")
        try:
            if file_path.suffix.lower() in {".md", ".txt"}:
                text = file_path.read_text(encoding="utf-8-sig").strip()
                print(text or "This file is empty.")
                continue

            reader = PdfReader(file_path)
            if reader.is_encrypted:
                print("This PDF is encrypted. Use an unencrypted copy.")
                continue

            for page_number, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                print(f"\n--- Page {page_number} ---")
                print(text or "No text found on this page. It may need OCR.")
        except UnicodeError:
            print("Could not decode this text file. Please save it as UTF-8.")
        except (OSError, PdfReadError) as error:
            print(f"Could not read this file ({type(error).__name__}).")


if __name__ == "__main__":
    main()
