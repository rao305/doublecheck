"""Offline tests for corpus scoring and explicit provider modes."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

import benchmark
from checker import Result


class BenchmarkTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixture_is_offline_and_uses_the_same_order_for_both_arms(self):
        adapter = AsyncMock()
        result = await benchmark.run("fixture", benchmark.MAX_CASES, adapter)
        self.assertEqual(result["pipeline_mode"], "fixture")
        adapter.assert_not_awaited()
        by_id = {row["id"]: row for row in result["cases"]}
        self.assertEqual(list(by_id), [case.id for case in benchmark.load_cases()])
        main = by_id["ad-before-main-exact-title"]
        self.assertEqual(main["rules"]["verdict"], "fits")
        self.assertEqual(main["rules"]["evidence_span"], main["expected_evidence_span"])
        self.assertEqual(
            main["pipeline"]["evidence_span"], main["expected_evidence_span"]
        )
        ad = by_id["ad-before-main-conflicting-model"]
        missing = by_id["variant-selection-missing"]
        for case in (ad, missing):
            self.assertEqual(case["rules"]["verdict"], "cannot_verify")
            self.assertEqual(case["pipeline"]["verdict"], "cannot_verify")

    async def test_live_adapter_call_cap_and_failures_are_separate(self):
        adapter = AsyncMock(side_effect=HTTPException(503, "private error detail"))
        report = await benchmark.run("live", 2, adapter)
        self.assertEqual(adapter.await_count, 2)
        self.assertEqual(report["summary"]["pipeline"]["provider_failures"], 2)
        self.assertEqual(report["summary"]["pipeline"]["abstentions"], 0)
        self.assertNotIn("private error detail", str(report))
        with self.assertRaises(ValueError):
            await benchmark.run("live", benchmark.MAX_CASES + 1, adapter)
        self.assertEqual(adapter.await_count, 2)

    async def test_non_fit_that_returns_fit_is_counted_separately(self):
        case = next(
            case
            for case in benchmark.load_cases()
            if case.expected.verdict == "cannot_verify"
        )
        candidate = Result(
            verdict="fits", reason="fixture", evidence="invented evidence"
        )
        observed = benchmark.observe(case, candidate)
        summary = benchmark.summarize([(case, observed)])
        self.assertEqual(summary["false_fits"], 1)
        self.assertEqual(summary["exact_correct_fits"], 0)
        self.assertIsNone(observed.evidence_span)

    async def test_corpus_requires_synthetic_before_calling_provider(self):
        adapter = AsyncMock()
        raw = benchmark.load_cases()[0].model_dump()
        raw["source"] = "private"
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "case.json").write_text(json.dumps([raw]), encoding="utf-8")
            with patch("benchmark.CORPUS", path), self.assertRaises(ValueError):
                await benchmark.run("live", 1, adapter)
        adapter.assert_not_awaited()
