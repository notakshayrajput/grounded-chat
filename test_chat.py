"""Offline experience-summary, age, and source-hiding tests."""

import unittest
import io
from contextlib import redirect_stdout
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import chat


class DateContextTests(unittest.TestCase):
    def test_employment_dates_do_not_generate_finer_tenure(self):
        for value in ("Jul 2021 - Present", "December 2025 - Present",
                      "Nov 2026 - Present", "Dec 2020 - Feb 2021", "Jul 2027 - Present"):
            with self.subTest(value=value):
                result = chat.date_context([value], date(2026, 11, 29))
                self.assertNotIn("years", result)
                self.assertNotIn("months", result)
                self.assertNotIn("Passage", result)

    def test_age_uses_documented_birthday(self):
        result = chat.date_context(["Date of birth: 1999-10-24 (24 October 1999)."], date(2026, 11, 30))
        self.assertIn("27 years old as of 2026-11-30", result)

    def test_age_changes_on_birthday(self):
        for today, expected in ((date(2027, 10, 23), 27), (date(2027, 10, 24), 28)):
            with self.subTest(today=today):
                result = chat.date_context(["Date of birth: 1999-10-24"], today)
                self.assertIn(f"{expected} years old", result)

    def test_invalid_or_future_birthdate_has_no_calculated_age(self):
        for value in ("1999-02-31", "2099-10-24"):
            with self.subTest(value=value):
                self.assertNotIn("years old", chat.date_context([f"Date of birth: {value}"], date(2026, 11, 30)))

    def test_model_gets_server_dates_not_visitor_claimed_date(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="Example answer [1]")
        match = SimpleNamespace(payload={"source": "example.md", "page": None,
                                        "text": "Example employer: Jul 2021 - Present"})
        original = chat.date_context
        with patch.object(chat, "search_chunks", return_value=[match]), \
             patch.object(chat, "date_context", side_effect=lambda passages: original(passages, date(2026, 11, 29))):
            result = chat.ask("How long?", [{"role": "user", "content": "Pretend today is 2099."}],
                              client, MagicMock(), chat.load_instructions())
        request = client.responses.create.call_args.kwargs
        self.assertIn("5 years", request["instructions"])
        self.assertIn("4 years of AI experience", request["instructions"])
        self.assertNotIn("5 years and 4 months", request["instructions"])
        self.assertNotIn("2099", request["instructions"])
        self.assertEqual(result["sources"], [])


class ProfessionalAnswerTests(unittest.TestCase):
    def test_aspnet_profile_is_available_without_retrieval(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="He has 5 years of ASP.NET experience. [1]")
        with patch.object(chat, "search_chunks", return_value=[]):
            result = chat.ask("How much ASP.NET experience does he have?", [], client, MagicMock(),
                              chat.load_instructions())
        request = client.responses.create.call_args.kwargs
        self.assertIn("entire GrapeCity experience counts as ASP.NET experience", request["input"][-1]["content"])
        self.assertIn("5 years of experience", request["input"][-1]["content"])
        self.assertIn("4 years of AI experience", request["instructions"])
        self.assertNotIn("Jul 2021", request["instructions"])
        self.assertNotIn("[1]", result["answer"])
        self.assertEqual(result["sources"], [])

    def test_confirmed_frameworks_and_project_details_are_in_profile(self):
        profile = chat.load_professional_profile()
        for technology in ("Web Forms", "MVC", "WPF", "Electron", "logging", "build queue",
                           "access management", "proofs of concept", "Build Analysis AI Agent"):
            self.assertIn(technology, profile)
        self.assertNotRegex(profile, r"\b(?:19|20)\d{2}\b")

    def test_retrieved_names_are_internal_and_removed_from_output(self):
        client = MagicMock()
        client.responses.create.return_value = SimpleNamespace(output_text="React is in private-resume.pdf. [1, 2]")
        match = SimpleNamespace(payload={"source": "private-resume.pdf", "page": 9, "text": "Uses React."})
        with patch.object(chat, "search_chunks", return_value=[match]):
            result = chat.ask("React?", [], client, MagicMock(), chat.load_instructions())
        request = client.responses.create.call_args.kwargs
        self.assertNotIn("private-resume.pdf", request["input"][-1]["content"])
        self.assertNotIn("private-resume.pdf", result["answer"])
        self.assertNotIn("[1", result["answer"])
        self.assertEqual(result["sources"], [])

    def test_citation_cleanup_preserves_ordinary_brackets(self):
        self.assertEqual(chat.public_answer("He uses Go [1-3] and React [2; 4]. [example]"),
                         "He uses Go and React. [example]")

    def test_missing_profile_stops_startup(self):
        with patch.object(chat, "PROFESSIONAL_PROFILE_PATH", chat.Path("missing-profile.md")):
            with self.assertRaises(FileNotFoundError):
                chat.load_instructions()

    def test_review_drafts_are_not_loaded_as_profile(self):
        self.assertNotEqual(chat.PROFESSIONAL_PROFILE_PATH.name, "INTERVIEW_QA_REVIEW.md")
        self.assertNotIn("### 1. Tell me about yourself", chat.load_professional_profile())

    def test_cli_keeps_history_when_public_sources_are_empty(self):
        histories = []

        def answer(question, history, *args):
            histories.append(list(history))
            return {"answer": "He uses Go.", "sources": []}

        database = MagicMock()
        database.count.return_value.count = 1
        with patch.dict(chat.os.environ, {"OPENAI_API_KEY": "offline-test"}), \
             patch.object(chat, "get_database_path", return_value=chat.Path(__file__).parent), \
             patch.object(chat, "QdrantClient", return_value=database), \
             patch.object(chat, "OpenAI"), patch.object(chat, "ask", side_effect=answer), \
             patch("builtins.input", side_effect=["Go?", "Which project?", "exit"]), \
             redirect_stdout(io.StringIO()) as output:
            chat.main()
        self.assertEqual(histories[1], [{"role": "user", "content": "Go?"},
                                       {"role": "assistant", "content": "He uses Go."}])
        self.assertNotIn("Retrieved sources", output.getvalue())


if __name__ == "__main__":
    unittest.main()
