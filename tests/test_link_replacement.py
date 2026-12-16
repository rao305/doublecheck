"""Approved-source and HTTP checks for one-way manufacturer replacement."""

import os
import unittest
from hashlib import sha256
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from doublecheck.link_app import create_link_app
from doublecheck.link_check import LineExtractor, LinkService
from doublecheck.link_sources import Manifest, PublicResearchProvider, fetch_html
from shortcut.guided_flow import run_guided

LISTING = "https://maker.example/p/cartridge"
SOURCE = "https://support.maker.example/article?articleId=0012"
FORWARD = "Part AX-30 replaces AX-3."
REVERSE = "Part AX-3 cannot replace AX-30 on units requiring an electronic cartridge."
CONDITION = "units requiring an electronic cartridge"
HTML = f"""
<h1>Cartridge service note</h1>
<h2>Replacement behavior</h2><p>{FORWARD}</p><p>{REVERSE}</p>
<h2>Other products</h2><p>AX-30XL replaces AX-3.</p>
"""
TOKEN = "fixture-only_" + "x" * 40


def registered(part, old, quote, relation, condition=None):
    return {
        "id": part,
        "label": part,
        "source_url": SOURCE,
        "source_query_key": "articleId",
        "expected_title": "Cartridge service note",
        "compatibility_heading": "Replacement behavior",
        "requirements_heading": None,
        "replacements": [
            {
                "replacement_part": part,
                "existing_part": old,
                "quote": quote,
                "relation": relation,
                "condition": condition,
                "row_sha256": sha256(quote.encode()).hexdigest(),
            }
        ],
    }


def manifest():
    return Manifest.model_validate(
        {
            "version": 1,
            "listings": [
                {
                    "listing_url": LISTING,
                    "manufacturer_domain": "maker.example",
                    "variants": [
                        registered("AX-30", "AX-3", FORWARD, "supports"),
                        registered("AX-3", "AX-30", REVERSE, "excludes", CONDITION),
                    ],
                }
            ],
        }
    )


class DirectionalEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.fetch = Mock(return_value=HTML)
        service = LinkService(
            PublicResearchProvider(manifest(), self.fetch), LineExtractor()
        )
        env = patch.dict(os.environ, {"DOUBLECHECK_APP_TOKEN": TOKEN})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(create_link_app(service))
        self.addCleanup(self.client.close)

    def post(self, payload):
        result = self.client.post(
            "/v2/check", json=payload, headers={"Authorization": "Bearer " + TOKEN}
        )
        return result.status_code, result.json()

    def check(self, **fields):
        status, body = self.post({"listing_url": LISTING, "guided": True, **fields})
        self.assertEqual(status, 200, body)
        return body

    def test_variant_part_and_direction_are_all_required(self):
        self.assertEqual(self.check()["state"], "needs_variant")
        wait = self.check(variant_id="AX-30")
        self.assertEqual(wait["missing_fact"]["kind"], "part_code")
        self.assertEqual(wait["missing_fact"]["source_url"], SOURCE)
        self.assertEqual(wait["missing_fact"]["quote"], FORWARD)
        for selected, old, expected in (
            ("AX-30", "AX-3", "fits"),
            ("AX-30", "AX-3XL", "cannot_verify"),
            ("AX-30", "AX-30", "cannot_verify"),
            ("AX-3", "AX-3", "cannot_verify"),
            ("AX-3", "AX-30", "does_not_fit"),
        ):
            with self.subTest(selected=selected, old=old):
                result = self.check(
                    variant_id=selected,
                    answers={"part_code": old, "condition_met": True},
                )
                self.assertEqual(result["verdict"], expected)
        self.assertEqual(self.check(variant_id="AX-300")["state"], "needs_variant")

    def test_reverse_keeps_the_qualifier_and_asks_only_for_missing_fact(self):
        pending = self.check(variant_id="AX-3", answers={"part_code": "AX-30"})
        self.assertEqual(pending["state"], "needs_fact")
        self.assertEqual(
            pending["missing_fact"],
            {
                "kind": "condition_met",
                "quote": CONDITION,
                "source_url": SOURCE,
                "component": None,
            },
        )
        result = self.check(
            variant_id="AX-3", answers={"part_code": "AX-30", "condition_met": False}
        )
        self.assertEqual(result["verdict"], "cannot_verify")
        self.assertIsNone(result["evidence"])
        confirmed = self.check(
            variant_id="AX-3", answers={"part_code": "AX-30", "condition_met": True}
        )
        self.assertEqual(confirmed["verdict"], "does_not_fit")
        self.assertEqual(confirmed["evidence"]["quote"], REVERSE)
        self.assertEqual(confirmed["evidence"]["source_url"], SOURCE)
        self.assertEqual(confirmed["evidence"]["conditions"], [CONDITION])

    def test_source_drift_or_moving_the_row_out_of_scope_fails_closed(self):
        for page in (
            HTML.replace(FORWARD, FORWARD + " Except in some models."),
            HTML.replace(f"<p>{FORWARD}</p>", "") + f"<p>{FORWARD}</p>",
            HTML.replace(FORWARD, f"{FORWARD}</p><p>{FORWARD}"),
        ):
            with self.subTest(page=page):
                self.fetch.return_value = page
                status, _ = self.post(
                    {
                        "listing_url": LISTING,
                        "variant_id": "AX-30",
                        "answers": {"part_code": "AX-3"},
                    }
                )
                self.assertEqual(status, 503)

    def test_queried_citations_render_but_queried_shopper_urls_stop(self):
        shown = run_guided(
            [LISTING], self.post, Mock(return_value="AX-30"), Mock(return_value="AX-3")
        )
        self.assertIn("“" + FORWARD + "”", shown)
        self.assertIn(SOURCE, shown)
        self.fetch.reset_mock()
        status, _ = self.post({"listing_url": LISTING + "?articleId=0012"})
        self.assertEqual(status, 422)
        self.fetch.assert_not_called()

    def test_numeric_query_is_pinned_to_the_registered_key_before_dns(self):
        resolver = Mock(return_value=["93.184.216.34"])
        connector = Mock()
        response = connector.return_value.getresponse.return_value
        response.status = 200
        response.getheader.side_effect = {
            "Content-Type": "text/html",
            "Content-Encoding": "identity",
        }.get
        response.read.return_value = b"<p>fixture</p>"
        self.assertEqual(
            fetch_html(SOURCE, resolver, connector, source_query_key="articleId"),
            "<p>fixture</p>",
        )
        self.assertEqual(
            connector.return_value.request.call_args.args,
            ("GET", "/article?articleId=0012"),
        )
        resolver.reset_mock()
        for url, key in (
            (SOURCE, None),
            (SOURCE, "different"),
            (SOURCE + "&articleId=9", "articleId"),
            (SOURCE.replace("0012", "%30"), "articleId"),
            (SOURCE + "#private", "articleId"),
            (SOURCE.replace("support.maker.example", "localhost"), "articleId"),
            (SOURCE.replace("0012", "https://example.test"), "articleId"),
        ):
            with self.subTest(url=url, key=key), self.assertRaises(ValueError):
                fetch_html(url, resolver, connector, source_query_key=key)
        resolver.assert_not_called()


if __name__ == "__main__":
    unittest.main()
