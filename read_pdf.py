"""Print text from PDFs in knowledge-base. Run: python read_pdf.py"""

from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

KNOWLEDGE_BASE = Path(__file__).parent / "knowledge-base"


def main():
    pdf_files = sorted(
        path for path in KNOWLEDGE_BASE.glob("*")
        if path.is_file() and path.suffix.lower() == ".pdf"
    )
    if not pdf_files:
        print(f"No PDFs found. Add a PDF to: {KNOWLEDGE_BASE}")
        return

    for pdf_path in pdf_files:
        print(f"\n=== {pdf_path.name} ===")
        try:
            reader = PdfReader(pdf_path)
            if reader.is_encrypted:
                print("This PDF is encrypted. Use an unencrypted copy.")
                continue

            for page_number, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                print(f"\n--- Page {page_number} ---")
                print(text or "No text found on this page. It may need OCR.")
        except (OSError, PdfReadError) as error:
            print(f"Could not read this PDF ({type(error).__name__}).")


if __name__ == "__main__":
    main()
