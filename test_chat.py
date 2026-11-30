"""Offline tenure, age and date tests. Run: python -m unittest -v test_chat test_api"""

import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import chat


class DateContextTests(unittest.TestCase):
    def test_years_and_months(self):
        result = chat.date_context(["Employment: Jul 2021 - Present"], date(2026, 11, 29))
        self.assertIn("approximately 5 years and 4 months", result)
        self.assertIn("November 2026", result)

    def test_year_boundary(self):
        result = chat.date_context(["December 2025 - Present"], date(2026, 1, 2))
        self.assertIn("0 years and 1 month", result)

    def test_same_month(self):
        result = chat.date_context(["Nov 2026 - Present"], date(2026, 11, 29))
        self.assertIn("approximately 0 years and 0 months", result)

    def test_ongoing_date_spellings(self):
        for value in ("July 2021 - Present", "Jul. 2021 – present", "JUL 2021 — Current"):
            with self.subTest(value=value):
                result = chat.date_context([value], date(2026, 11, 29))
                self.assertIn("5 years and 4 months", result)

    def test_finished_work_not_extended_to_today(self):
        result = chat.date_context(["Dec 2020 - Feb 2021"], date(2026, 11, 29))
        self.assertNotIn("approximately", result)

    def test_future_start_does_not_produce_negative_tenure(self):
        result = chat.date_context(["Jul 2027 - Present"], date(2026, 11, 29))
        self.assertNotIn("approximately", result)

    def test_calculation_keeps_passage_reference(self):
        result = chat.date_context(["No employment dates.", "Jul 2021 - Present"], date(2026, 11, 29))
        self.assertIn("Passage [2]", result)
        self.assertNotIn("Passage [1]", result)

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
        self.assertIn("5 years and 4 months", request["instructions"])
        self.assertNotIn("2099", request["instructions"])
        self.assertEqual(result["sources"][0]["id"], 1)


if __name__ == "__main__":
    unittest.main()
