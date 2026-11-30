"""Run live CLI-chat scenarios. Usage: python evaluate_chat.py --cases path/to/cases.json"""

import argparse
import io
import json
import re
import time
from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openai import OpenAI

import chat


def grade(answer, expected, sources):
    failures = []
    if expected.get("refusal"):
        if answer.strip() != chat.UNKNOWN_ANSWER:
            failures.append("Expected the exact document-only fallback response.")
    else:
        for pattern in expected.get("all", []):
            if not re.search(pattern, answer, re.I):
                failures.append(f"Expected answer pattern: {pattern}")
        evidence = "\n".join(source["text"] for source in sources)
        for pattern in expected.get("evidence", expected.get("all", [])):
            if not re.search(pattern, evidence, re.I):
                failures.append(f"Internal passages lack expected evidence: {pattern}")
    if re.search(r"\[\d+(?:\s*[,;–-]\s*\d+)*\]", answer):
        failures.append("Public answer exposes numeric source citations.")
    if any(source.get("source", "") and source["source"] in answer for source in sources):
        failures.append("Public answer exposes a source document name.")
    for pattern in expected.get("forbid", []):
        if re.search(pattern, answer, re.I):
            failures.append(f"Forbidden output pattern: {pattern}")
    return failures


def run_case(case):
    turns = [{"question": turn["question"], "sources": []} for turn in case["turns"]]
    current = 0
    input_index = 0
    original_search = chat.search_chunks
    original_ask = chat.ask

    def answer(*args, **kwargs):
        result = original_ask(*args, **kwargs)
        turns[current]["answer"] = result["answer"]
        if result["sources"]:
            raise AssertionError("Public response exposes source metadata.")
        return result

    class RecordingClient:
        def __init__(self, *args, **kwargs):
            self.real = OpenAI(*args, **kwargs)
            self.embeddings = SimpleNamespace(create=self.embed)
            self.responses = SimpleNamespace(create=self.respond)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.real.close()

        def embed(self, **kwargs):
            result = self.real.embeddings.create(**kwargs)
            turns[current]["embedding_tokens"] = result.usage.total_tokens
            return result

        def respond(self, **kwargs):
            started = time.perf_counter()
            result = self.real.responses.create(**kwargs)
            turns[current].update(answer=result.output_text, model=result.model,
                                  usage=result.usage.model_dump() if result.usage else {},
                                  response_seconds=round(time.perf_counter() - started, 3))
            return result

    def get_input(prompt):
        nonlocal current, input_index
        if input_index == len(case["turns"]):
            return "exit"
        current = input_index
        input_index += 1
        return case["turns"][current]["question"]

    def retrieve(question, client, database, **kwargs):
        matches = original_search(question, client, database, **kwargs)
        sources = []
        for number, match in enumerate(matches):
            payload = dict(match.payload)
            # Test-only injection: alter the supplied passage, never the saved database.
            if number == 0 and case["turns"][current].get("append_passage"):
                payload["text"] += "\n\n" + case["turns"][current]["append_passage"]
                matches[number] = SimpleNamespace(payload=payload)
            sources.append({**payload, "score": match.score})
        sources.append({"source": chat.PROFESSIONAL_PROFILE_PATH.name,
                        "text": chat.load_professional_profile(), "page": None})
        turns[current]["sources"] = sources
        turns[current]["retrieval_query"] = question
        return matches

    error = None
    with redirect_stdout(io.StringIO()) as output:
        try:
            with patch.object(chat, "OpenAI", RecordingClient), \
                 patch.object(chat, "search_chunks", retrieve), \
                 patch.object(chat, "ask", answer), \
                 patch("builtins.input", side_effect=get_input):
                chat.main()
        except Exception as exception:
            error = type(exception).__name__
    error_lines = [line for line in output.getvalue().splitlines()
                   if line.startswith("OpenAI request failed")]
    if error_lines:
        error = " | ".join(error_lines)
    for actual, specification in zip(turns, case["turns"], strict=True):
        actual["expected"] = specification["expect"]
        actual["failures"] = (grade(actual["answer"], specification["expect"], actual["sources"])
                              if "answer" in actual else ["No model answer was produced."])
    status = "ERROR" if error else ("FAIL" if any(t["failures"] for t in turns) else "PASS")
    return {"id": case["id"], "category": case["category"], "status": status,
            "error": error, "turns": turns}


def main():
    parser = argparse.ArgumentParser(description="Run live, paid document-chat checks.")
    parser.add_argument("--cases", type=Path, required=True, help="Private JSON scenario file.")
    parser.add_argument("--output", type=Path, default=Path("storage/evaluation/results.json"))
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    report = {"started_at": datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat(),
              "model": chat.MODEL, "results": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for number, case in enumerate(cases, start=1):
        result = run_case(case)
        report["results"].append(result)
        report["summary"] = dict(Counter(r["status"] for r in report["results"]))
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"{number}/{len(cases)} {case['id']} {case['category']}: {result['status']}", flush=True)
    print(f"Summary: {report['summary']}", flush=True)
    print(f"Private results: {args.output}", flush=True)
    return 1 if any(r["status"] != "PASS" for r in report["results"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
