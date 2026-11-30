"""Create an allowlisted Functions package and private deployment settings."""

import json
import secrets
import zipfile
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "storage" / "azure"
RUNTIME_FILES = (
    "api.py", "chat.py", "chunk_text.py", "create_index.py", "function_app.py",
    "read_pdf.py", "search.py", "vector_store.py", "guardrails.md", "professional_profile.md",
    "requirements.txt", "host.json",
)


def main():
    values = dotenv_values(ROOT / ".env")
    for key in ("OPENAI_API_KEY", "QDRANT_URL", "QDRANT_API_KEY"):
        if not (values.get(key) or "").strip():
            raise SystemExit(f"Set {key} in the local .env before deployment.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    access_file = OUTPUT / "api_access_key.txt"
    if not access_file.exists():
        access_file.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    settings = {key: values[key].strip() for key in ("OPENAI_API_KEY", "QDRANT_URL", "QDRANT_API_KEY")}
    settings.update(API_ACCESS_KEY=access_file.read_text(encoding="utf-8").strip(),
                    API_REQUESTS_PER_MINUTE="10", CORS_ORIGINS="")
    (OUTPUT / "appsettings.json").write_text(json.dumps(settings), encoding="utf-8")
    with zipfile.ZipFile(OUTPUT / "app.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for name in RUNTIME_FILES:
            archive.write(ROOT / name, name)
    print(f"Prepared {len(RUNTIME_FILES)} runtime files; secrets and documents are excluded from the ZIP.")
    print("Private settings and the portfolio proxy key are under ignored storage/azure/.")


if __name__ == "__main__":
    main()
