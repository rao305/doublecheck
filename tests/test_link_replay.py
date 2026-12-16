"""Offline replay tests use synthetic facts and no model runtime."""

import copy
import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from doublecheck.link_check import LineExtractor
from experiments.link_replay import Corpus, ModelExtractor, replay

FIXTURE = Path(__file__).parent.parent / "examples" / "link-replay.synthetic.json"


class LinkReplayTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_both_extractors_use_same_verifier(self):
        corpus = Corpus.model_validate_json(json.dumps(self.data))
        output = '{"facts":[{"document":0,"device":"Tablet A20 Pro",'
        output += '"quote":"Tablet A20 Pro","relation":"supports"}]}'
        rules = replay(corpus, "dev", LineExtractor())
        model = replay(corpus, "dev", ModelExtractor(lambda _: output))
        for metric in (
            "correct",
            "incorrect_fits",
            "correct_resolutions",
            "abstentions",
        ):
            self.assertEqual(rules[metric], model[metric])
        self.assertEqual(model["correct_resolutions"], 1)
        self.assertEqual(model["abstentions"], 1)

    def test_adapter_rejects_invented_spans(self):
        corpus = Corpus.model_validate_json(json.dumps(self.data))
        output = '{"facts":[{"document":0,"device":"Tablet A20 Pro",'
        output += '"quote":"Fits Tablet A20 Pro","relation":"supports"}]}'
        report = replay(corpus, "dev", ModelExtractor(lambda _: output))
        self.assertEqual(report["rejected_spans"], 2)
        self.assertEqual(report["correct_resolutions"], 0)
        self.assertEqual(report["incorrect_fits"], 0)

    def test_adapter_cannot_turn_verbatim_near_match_into_a_fit(self):
        corpus = Corpus.model_validate_json(json.dumps(self.data))
        output = '{"facts":[{"document":0,"device":"Tablet A20",'
        output += '"quote":"Tablet A20 Pro","relation":"supports"}]}'
        report = replay(corpus, "dev", ModelExtractor(lambda _: output))
        self.assertEqual(report["rejected_spans"], 0)
        self.assertEqual(report["correct_resolutions"], 0)
        self.assertEqual(report["incorrect_fits"], 0)

    def test_repeated_source_across_splits_is_rejected(self):
        new_family = copy.deepcopy(self.data["families"][0])
        new_family.update(id="other-family", split="holdout", cases=[])
        self.data["families"].append(new_family)
        with self.assertRaisesRegex(ValidationError, "appears in both splits"):
            Corpus.model_validate_json(json.dumps(self.data))

    def test_gold_evidence_must_exist(self):
        self.data["families"][0]["cases"][0]["expected"]["quote"] = "Fabricated"
        with self.assertRaisesRegex(ValidationError, "Expected quote is absent"):
            Corpus.model_validate_json(json.dumps(self.data))


if __name__ == "__main__":
    unittest.main()
