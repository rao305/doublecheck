"""Verify the checked-in synthetic OCR corpus with offline model facts."""
import json
import unittest
from pathlib import Path

from checker import Check, Facts, decide


class CorpusTests(unittest.TestCase):
    def test_synthetic_corpus(self):
        corpus = Path(__file__).parent / "tests/corpus/cases.json"
        cases = json.loads(corpus.read_text(encoding="utf-8"))
        self.assertTrue(cases)
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertEqual(case["source"], "synthetic")
                self.assertTrue(case["scenario"])
                request = Check.model_validate(case["request"])
                facts = Facts.model_validate(case["facts"])
                result = decide(request, facts)
                self.assertEqual(
                    {"verdict": result.verdict, "evidence": result.evidence},
                    case["expected"],
                )
                if result.evidence is not None:
                    self.assertIn(result.evidence, request.listing_text)
