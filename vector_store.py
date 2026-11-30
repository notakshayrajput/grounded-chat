"""Open the local index for development or a managed Qdrant cluster."""

import os
from urllib.parse import urlsplit

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from create_index import get_database_path

DATABASE_ERRORS = (ResponseHandlingException, UnexpectedResponse)


def is_azure():
    return bool(os.getenv("WEBSITE_HOSTNAME") or os.getenv("WEBSITE_INSTANCE_ID"))


def open_database(*, local_path=None, http_threads=False, require_remote=False):
    url = os.getenv("QDRANT_URL", "").strip()
    key = os.getenv("QDRANT_API_KEY", "").strip()
    if url or key:
        parsed = urlsplit(url)
        if (not url or not key or parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in ("", "/")):
            raise RuntimeError("Set QDRANT_URL to an HTTPS cluster endpoint and QDRANT_API_KEY to its key.")
        return QdrantClient(url=url, api_key=key, timeout=15, prefer_grpc=False)
    if require_remote or is_azure():
        raise RuntimeError("Azure requires QDRANT_URL and QDRANT_API_KEY; local storage is not supported.")
    path = local_path if local_path is not None else get_database_path()
    if not path.exists():
        raise RuntimeError("Run create_index.py before starting the API.")
    return QdrantClient(path=str(path), force_disable_check_same_thread=http_threads)
