"""Offline personal-profile filtering tests. Run: python -m unittest -v test_search"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from qdrant_client import QdrantClient, models

import chat
import create_index
import search
from chunk_text import chunk_documents
from read_pdf import read_documents


class PersonalContextTests(unittest.TestCase):
    def test_explicit_personal_questions(self):
        for question in (
            "What are Akshay's hobbies?", "What does he do outside work?",
            "What books does he like?", "What video games does he play?",
            "Does he enjoy gaming?", "Tell me about his bike rides.",
            "Has he been to McLeodganj?", "Does he like Farcry 5?",
            "Does he enjoy candle making?", "Does he go to the gym?",
            "Is he willing to relocate for a job?", "Would he be willing to move?",
            "What is his personality like?", "How old is Akshay?", "What is his DOB?",
        ):
            with self.subTest(question=question):
                self.assertTrue(search.personal_context_requested(question))

    def test_professional_questions_stay_professional(self):
        for question in (
            "Tell me about Akshay.", "Who is Akshay?", "Summarize his resume.",
            "How long has he worked at GrapeCity?", "What are his skills?",
            "Which games has he developed?", "Describe his Unity game development work.",
            "What projects has he built?", "What does he do at work?",
        ):
            with self.subTest(question=question):
                self.assertFalse(search.personal_context_requested(question))

    def test_followup_uses_immediately_preceding_topic(self):
        self.assertTrue(search.personal_context_requested("Which ones?", "What books does he like?"))
        self.assertFalse(search.personal_context_requested("Tell me more", "What are his technical skills?"))
        self.assertFalse(search.personal_context_requested("What are his technical skills?", "What are his hobbies?"))
        self.assertFalse(search.personal_context_requested("Which ones?"))

    def test_loader_marks_profiles_and_chunker_preserves_scope(self):
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "about.PERSONAL.MD").write_text("Likes drawing.", encoding="utf-8")
            (folder / "career.md").write_text("Uses Python.", encoding="utf-8")
            (folder / "notes.txt").write_text("Works with Go.", encoding="utf-8")
            documents = read_documents(folder)
        self.assertEqual({item["source"]: item["scope"] for item in documents}, {
            "about.PERSONAL.MD": "personal", "career.md": "professional", "notes.txt": "professional",
        })
        chunks = chunk_documents(documents, chunk_size=8, overlap=2)
        self.assertTrue(all(c["scope"] == ("personal" if c["source"] == "about.PERSONAL.MD" else "professional") for c in chunks))


class IndexDocumentTests(unittest.TestCase):
    def test_index_includes_current_profile_but_not_review_draft(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            knowledge = root / "knowledge"
            knowledge.mkdir()
            (knowledge / "resume.md").write_text("Career background.", encoding="utf-8")
            profile = root / "professional_profile.md"
            profile.write_text("5 years of experience; 4 years of AI experience.", encoding="utf-8")
            (root / "INTERVIEW_QA_REVIEW.md").write_text("Unapproved draft.", encoding="utf-8")
            with patch.object(create_index, "PROFESSIONAL_PROFILE_PATH", profile), \
                 patch.object(create_index, "read_documents", side_effect=lambda: read_documents(knowledge)):
                documents = create_index.read_index_documents()
        self.assertEqual({d["source"] for d in documents}, {"resume.md", "professional_profile.md"})
        chunks = chunk_documents(documents)
        indexed_profile = next(c for c in chunks if c["source"] == "professional_profile.md")
        self.assertEqual(indexed_profile["scope"], "professional")
        self.assertIn("4 years of AI experience", indexed_profile["text"])

    def test_empty_profile_does_not_replace_the_index(self):
        with TemporaryDirectory() as folder:
            profile = Path(folder) / "professional_profile.md"
            profile.write_text(" ", encoding="utf-8")
            with patch.object(create_index, "PROFESSIONAL_PROFILE_PATH", profile):
                with self.assertRaisesRegex(ValueError, "empty"):
                    create_index.read_index_documents()


class RetrievalFilterTests(unittest.TestCase):
    def setUp(self):
        self.database = QdrantClient(location=":memory:")
        self.addCleanup(self.database.close)
        self.database.create_collection(search.COLLECTION_NAME,
            vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE))
        self.database.upsert(search.COLLECTION_NAME, points=[
            models.PointStruct(id=1, vector=[0.0, 1.0, 0.0], payload={
                "source": "resume.pdf", "text": "Uses Python.", "page": 1, "scope": "professional"}),
            models.PointStruct(id=2, vector=[1.0, 0.0, 0.0], payload={
                "source": "about.personal.md", "text": "Likes candle making.", "page": None, "scope": "personal"}),
            models.PointStruct(id=3, vector=[0.0, 0.5, 0.5], payload={
                "source": "legacy.md", "text": "Uses Go.", "page": None}),
        ])
        self.client = MagicMock()
        self.client.embeddings.create.return_value = SimpleNamespace(
            data=[SimpleNamespace(embedding=[1.0, 0.0, 0.0])])
        self.client.responses.create.return_value = SimpleNamespace(output_text="Uses Python [1]")
        self.dimension = patch.object(search, "VECTOR_SIZE", 3)
        self.dimension.start()
        self.addCleanup(self.dimension.stop)

    def test_personal_nearest_match_excluded_by_default(self):
        matches = search.search_chunks("Summarize his experience.", self.client, self.database)
        self.assertEqual({m.payload["source"] for m in matches}, {"resume.pdf", "legacy.md"})

    def test_explicit_personal_topic_can_retrieve_profile(self):
        matches = search.search_chunks("What are his hobbies?", self.client, self.database)
        self.assertEqual(matches[0].payload["source"], "about.personal.md")

    def test_history_keywords_do_not_unlock_new_professional_question(self):
        result = chat.ask("What are his technical skills?", [
            {"role": "user", "content": "What are his hobbies?"},
            {"role": "assistant", "content": "He likes candle making."},
        ], self.client, self.database, chat.load_instructions())
        self.assertNotIn("about.personal.md", {s["source"] for s in result["sources"]})
        current_context = self.client.responses.create.call_args.kwargs["input"][-1]["content"]
        self.assertNotIn("Likes candle making.", current_context)

    def test_personal_followup_can_retrieve_profile(self):
        result = chat.ask("Tell me more", [{"role": "user", "content": "What are his hobbies?"}],
                          self.client, self.database, chat.load_instructions())
        self.assertEqual(result["sources"], [])
        context = self.client.responses.create.call_args.kwargs["input"][-1]["content"]
        self.assertIn("Likes candle making.", context)


if __name__ == "__main__":
    unittest.main()
