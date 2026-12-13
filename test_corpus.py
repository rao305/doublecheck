"""Verify the checked-in synthetic OCR corpus with offline model facts."""

import json
import unittest
from pathlib import Path

from checker import Check, Facts, decide


class CorpusTests(unittest.TestCase):
    def test_synthetic_corpus(self):
        corpus = Path(__file__).parent / "tests/corpus"
        cases = [
            case
            for path in sorted(corpus.glob("*.json"))
            for case in json.loads(path.read_text(encoding="utf-8"))
        ]
        self.assertTrue(cases)
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        false_fits: list[str] = []
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertEqual(case["source"], "synthetic")
                self.assertTrue(case["scenario"])
                request = Check.model_validate(case["request"])
                facts = Facts.model_validate(case["facts"])
                result = decide(request, facts)
                if result.verdict == "fits" and case["expected"]["verdict"] != "fits":
                    false_fits.append(case["id"])
                    continue
                self.assertEqual(
                    {"verdict": result.verdict, "evidence": result.evidence},
                    case["expected"],
                )
                if result.evidence is not None:
                    self.assertIn(result.evidence, request.listing_text)
        self.assertEqual(false_fits, [], "False fits in the synthetic corpus")
