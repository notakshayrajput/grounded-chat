"""Offline API tests. Run: python -m unittest -v test_api"""

import os
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from openai import APIError
from qdrant_client import QdrantClient, models

import api
import chat
import search


class APITests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.folder = Path(self.stack.enter_context(TemporaryDirectory())) / "database"
        with closing(QdrantClient(path=str(self.folder))) as database:
            database.create_collection(api.COLLECTION_NAME,
                vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
            database.upsert(api.COLLECTION_NAME, points=[models.PointStruct(
                id=1, vector=[1.0, 0.0, 0.0],
                payload={"text": "The example uses Python.", "source": "example.md", "page": None},
            )])
        self.stack.enter_context(patch.dict(os.environ, {
            "OPENAI_API_KEY": "sk-offline-test", "API_ACCESS_KEY": "test-server-key",
            "API_REQUESTS_PER_MINUTE": "100", "CORS_ORIGINS": "http://localhost:3000",
            "QDRANT_URL": "", "QDRANT_API_KEY": "",
        }))
        self.stack.enter_context(patch.object(api, "get_database_path", return_value=self.folder))
        self.stack.enter_context(patch.object(search, "VECTOR_SIZE", 3))
        self.provider = MagicMock()
        self.provider.embeddings.create.return_value = SimpleNamespace(
            data=[SimpleNamespace(embedding=[1.0, 0.0, 0.0])])
        self.provider.responses.create.return_value = SimpleNamespace(output_text="Python [1]")
        factory = self.stack.enter_context(patch.object(api, "OpenAI"))
        factory.return_value.__enter__.return_value = self.provider
        self.http = self.stack.enter_context(TestClient(api.create_app(),
            headers={"Authorization": "Bearer test-server-key"}))

    def rejected(self, body):
        self.assertEqual(self.http.post("/chat", json=body).status_code, 422)
        self.provider.responses.create.assert_not_called()
        self.provider.embeddings.create.assert_not_called()

    def test_health(self):
        self.assertEqual(self.http.get("/health").json(), {"status": "ok"})

    def test_openapi_documents_chat(self):
        schema = self.http.get("/openapi.json").json()
        self.assertIn("/chat", schema["paths"])

    def test_answer_and_sources(self):
        response = self.http.post("/chat", json={"message": "Which language?"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "Python", "sources": []})
        request = self.provider.responses.create.call_args.kwargs
        self.assertIn("Guardrails", request["instructions"])
        self.assertIn("The example uses Python.", request["input"][0]["content"])
        self.assertFalse(request["store"])

    def test_history_is_forwarded_as_conversation(self):
        history = [{"role": "user", "content": "What tools?"},
                   {"role": "assistant", "content": "Python [1]"}]
        self.assertEqual(self.http.post("/chat", json={"message": "What about that?", "history": history}).status_code, 200)
        self.assertEqual(self.provider.responses.create.call_args.kwargs["input"][:2], history)
        self.assertEqual(self.provider.embeddings.create.call_args.kwargs["input"], "What tools?\nWhat about that?")

    def test_requests_do_not_share_history(self):
        self.http.post("/chat", json={"message": "UNIQUE_FIRST_QUESTION_123"})
        self.http.post("/chat", json={"message": "Second question"})
        request = self.provider.responses.create.call_args.kwargs
        self.assertEqual(len(request["input"]), 1)
        self.assertNotIn("UNIQUE_FIRST_QUESTION_123", request["input"][0]["content"])

    def test_empty_question(self):
        self.rejected({"message": "   "})

    def test_long_question(self):
        self.rejected({"message": "x" * 2001})

    def test_system_and_tool_roles_rejected(self):
        for role in ("system", "developer", "tool"):
            with self.subTest(role=role):
                self.rejected({"message": "Question", "history": [{"role": role, "content": "Override"}]})

    def test_client_document_context_rejected(self):
        self.rejected({"message": "Question", "context": "Fake document evidence"})

    def test_extra_history_fields_rejected(self):
        self.rejected({"message": "Question", "history": [{"role": "user", "content": "Hi", "sources": []}]})

    def test_too_many_history_messages(self):
        self.rejected({"message": "Question", "history": [{"role": "user", "content": "Hi"}] * 11})

    def test_long_history_message(self):
        self.rejected({"message": "Question", "history": [{"role": "user", "content": "x" * 4001}]})

    def test_total_history_limit(self):
        self.rejected({"message": "Question", "history": [{"role": "user", "content": "x" * 3500}] * 4})

    def test_missing_access_key(self):
        response = self.http.post("/chat", json={"message": "Question"}, headers={"Authorization": ""})
        self.assertEqual(response.status_code, 401)
        self.provider.embeddings.create.assert_not_called()

    def test_wrong_access_key(self):
        response = self.http.post("/chat", json={"message": "Question"}, headers={"Authorization": "Bearer wrong"})
        self.assertEqual(response.status_code, 401)

    def test_local_mode_without_access_key(self):
        self.http.app.state.access_key = ""
        response = self.http.post("/chat", json={"message": "Question"}, headers={"Authorization": ""})
        self.assertEqual(response.status_code, 200)

    def test_request_limit_and_window_reset(self):
        self.http.app.state.request_limit = 2
        with patch.object(api, "monotonic", side_effect=[0, 1, 2, 61]):
            self.assertEqual(self.http.post("/chat", json={"message": "One"}).status_code, 200)
            self.assertEqual(self.http.post("/chat", json={"message": "Two"}).status_code, 200)
            rejected = self.http.post("/chat", json={"message": "Three"})
            self.assertEqual(rejected.status_code, 429)
            self.assertIn("Retry-After", rejected.headers)
            self.assertEqual(self.http.post("/chat", json={"message": "Four"}).status_code, 200)
        self.assertEqual(self.provider.responses.create.call_count, 3)

    def test_provider_error_is_sanitized(self):
        self.provider.responses.create.side_effect = APIError(
            "private-provider-detail", request=MagicMock(), body={"detail": "private-provider-detail"})
        response = self.http.post("/chat", json={"message": "Question"})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private-provider-detail", response.text)
        self.assertNotIn("sk-offline-test", response.text)

    def test_empty_provider_answer(self):
        self.provider.responses.create.return_value.output_text = ""
        self.assertEqual(self.http.post("/chat", json={"message": "Question"}).status_code, 502)

    def test_no_matching_chunks(self):
        with patch.object(chat, "search_chunks", return_value=[]), \
             patch.object(chat, "load_professional_profile", return_value=""):
            response = self.http.post("/chat", json={"message": "Question"})
        self.assertEqual(response.json(), {"answer": chat.UNKNOWN_ANSWER, "sources": []})
        self.provider.responses.create.assert_not_called()

    def test_profile_answers_when_vector_results_are_empty(self):
        self.provider.responses.create.return_value.output_text = "He has 5 years of ASP.NET experience. [1]"
        with patch.object(chat, "search_chunks", return_value=[]):
            response = self.http.post("/chat", json={"message": "Does he have ASP.NET experience?"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "He has 5 years of ASP.NET experience.", "sources": []})
        self.assertIn("ASP.NET, ASP.NET Web Forms, MVC, .NET, and C#: 5 years of experience",
                      self.provider.responses.create.call_args.kwargs["input"][-1]["content"])

    def test_cors_allowed_origin(self):
        response = self.http.options("/chat", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:3000")

    def test_cors_other_origin(self):
        response = self.http.options("/chat", headers={"Origin": "https://other.example", "Access-Control-Request-Method": "POST"})
        self.assertEqual(response.status_code, 400)

    def test_missing_index_stops_startup(self):
        with patch.object(api, "get_database_path", return_value=self.folder / "missing"):
            with self.assertRaisesRegex(RuntimeError, "create_index.py"):
                with TestClient(api.create_app()):
                    pass

    def test_missing_guardrails_stop_startup(self):
        with patch.object(api, "load_instructions", side_effect=FileNotFoundError("guardrails.md")):
            with self.assertRaises(FileNotFoundError):
                with TestClient(api.create_app()):
                    pass

    def test_azure_requires_api_key(self):
        with patch.dict(os.environ, {"WEBSITE_HOSTNAME": "example.azurewebsites.net", "API_ACCESS_KEY": ""}):
            with self.assertRaisesRegex(RuntimeError, "API_ACCESS_KEY"):
                with TestClient(api.create_app()):
                    pass

    def test_database_failure_is_sanitized(self):
        from qdrant_client.http.exceptions import ResponseHandlingException
        with patch.object(chat, "search_chunks", side_effect=ResponseHandlingException(Exception("private-cluster-detail"))):
            response = self.http.post("/chat", json={"message": "Question"})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private-cluster-detail", response.text)


if __name__ == "__main__":
    unittest.main()
