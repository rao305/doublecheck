"""Exercise the Shortcut recipe's state transitions through the local v2 API."""

import os
import unittest
from datetime import UTC, datetime
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from doublecheck.link_app import create_link_app
from doublecheck.link_check import (
    Document,
    LineExtractor,
    LinkService,
    Product,
    Research,
)
from shortcut.guided_flow import CHECK_FAILED, MAX_REQUESTS, run_guided

LISTING = "https://store.example/products/demo"
SOURCE = "https://maker.example/specs/demo"
TOKEN = "fixture-only_" + "x" * 40


def product(identifier, entries, *conditions):
    return Product(
        id=identifier,
        label="Travel accessory",
        documents=[
            Document(
                source_url=SOURCE,
                fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
                compatibility=entries,
                conditions=list(conditions),
            )
        ],
    )


class GuidedShareTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {"DOUBLECHECK_APP_TOKEN": TOKEN})
        environment.start()
        self.addCleanup(environment.stop)
        self.provider = Mock()
        self.client = TestClient(
            create_link_app(LinkService(self.provider, LineExtractor())),
            client=("127.0.0.1", 62000),
        )
        self.addCleanup(self.client.close)
        self.requests = []

    def post(self, payload):
        self.requests.append(payload)
        response = self.client.post(
            "/v2/check", json=payload, headers={"Authorization": "Bearer " + TOKEN}
        )
        return response.status_code, response.json()

    def test_variant_then_multiple_questions_retains_url_and_answers(self):
        self.provider.lookup.return_value = Research(
            variants=[
                product("alternate", "Fits Base R4"),
                product(
                    "chosen",
                    "Fits Base R9",
                    "Compatibility applies to: component model (collection dock)",
                    "Supported use: collecting debris",
                    "Required condition: dock is connected to power",
                ),
            ]
        )
        chooser = Mock(return_value="chosen")
        ask = Mock(side_effect=["collecting debris", "Base R9", True])
        shown = run_guided([LISTING], self.post, chooser, ask)
        self.assertEqual(
            chooser.call_args.args[1],
            {
                "Travel accessory (alternate)": "alternate",
                "Travel accessory (chosen)": "chosen",
            },
        )
        self.assertEqual(
            [x.args[1].kind for x in ask.call_args_list],
            ["intended_use", "component_model", "condition_met"],
        )
        self.assertTrue(all(x.args[1].source_url == SOURCE for x in ask.call_args_list))
        self.assertTrue(
            all(
                row["listing_url"] == LISTING and row["guided"] is True
                for row in self.requests
            )
        )
        self.assertEqual(len(self.requests), 5)
        self.assertEqual(
            [row.get("variant_id") for row in self.requests],
            [None, "chosen", "chosen", "chosen", "chosen"],
        )
        self.assertEqual(
            [row["answers"] for row in self.requests],
            [
                {},
                {},
                {"intended_use": "collecting debris"},
                {"intended_use": "collecting debris", "component_model": "Base R9"},
                {
                    "intended_use": "collecting debris",
                    "condition_met": True,
                    "component_model": "Base R9",
                },
            ],
        )
        self.assertIn("“Fits Base R9”\n" + SOURCE, shown)
        self.assertIn("Required condition: dock is connected to power", shown)
        self.assertTrue(shown.startswith("Fits under the stated conditions\n"))

    def test_no_unknown_or_empty_answer_stops_before_another_request(self):
        self.provider.lookup.return_value = Research(
            variants=[product("one", "Fits Tern A", "Required condition: powered")]
        )
        for answer in (False, None, "", "Not sure"):
            with self.subTest(answer=answer):
                self.requests.clear()
                result = run_guided(
                    [LISTING], self.post, Mock(), Mock(side_effect=["Tern A", answer])
                )
                self.assertEqual(result, "Cannot verify compatibility.")
                self.assertEqual(len(self.requests), 2)

    def test_device_question_returns_exact_quote(self):
        self.provider.lookup.return_value = Research(
            variants=[product("one", "Fits Tern A")]
        )
        ask = Mock(return_value="Tern A")
        shown = run_guided([LISTING], self.post, Mock(), ask)
        self.assertEqual(ask.call_args.args[1].kind, "device_model")
        self.assertEqual(self.requests[-1]["device_model"], "Tern A")
        self.assertEqual(self.requests[-1]["variant_id"], "one")
        self.assertIn("“Fits Tern A”\n" + SOURCE, shown)

    def test_cancel_variant_stops_after_the_initial_post(self):
        self.provider.lookup.return_value = Research(
            variants=[product("first", "Fits Tern A"), product("second", "Fits Tern B")]
        )
        choose = Mock(return_value=None)
        ask = Mock()
        result = run_guided([LISTING], self.post, choose, ask)
        self.assertEqual(result, "Cannot verify compatibility.")
        choose.assert_called_once()
        ask.assert_not_called()
        self.assertEqual([row["listing_url"] for row in self.requests], [LISTING])

    def test_cancel_device_after_selecting_a_variant_stops_before_a_third_post(self):
        self.provider.lookup.return_value = Research(
            variants=[product("first", "Fits Tern A"), product("second", "Fits Tern B")]
        )
        ask = Mock(return_value=None)
        result = run_guided([LISTING], self.post, Mock(return_value="second"), ask)
        self.assertEqual(result, "Cannot verify compatibility.")
        ask.assert_called_once()
        self.assertEqual(ask.call_args.args[1].kind, "device_model")
        self.assertEqual(
            [(row["listing_url"], row.get("variant_id")) for row in self.requests],
            [(LISTING, None), (LISTING, "second")],
        )

    def test_invalid_inputs_and_repeated_question_never_overwrite_state(self):
        post = Mock()
        for urls in ([], [LISTING, LISTING], [LISTING + "?tracking=1"]):
            run_guided(urls, post, Mock(), Mock())
        post.assert_not_called()
        malformed = {
            "state": "needs_device",
            "product": {"id": "one", "label": "Travel accessory"},
            "question": "What is the full device model?",
            "missing_fact": {
                "kind": "device_model",
                "source_url": SOURCE,
                "quote": "Fits Tern A",
            },
        }
        post = Mock(return_value=(200, malformed))
        ask = Mock(return_value="Tern A")
        self.assertEqual(run_guided([LISTING], post, Mock(), ask), CHECK_FAILED)
        self.assertEqual(post.call_count, 2)
        ask.assert_called_once()

    def test_request_cap_and_http_errors(self):
        # Lowering the cap for this fixture proves the last iteration never prompts
        # for an answer it cannot send.
        self.assertEqual(MAX_REQUESTS, 6)
        self.provider.lookup.return_value = Research(
            variants=[product("one", "Fits Tern A")]
        )
        ask = Mock()
        with patch("shortcut.guided_flow.MAX_REQUESTS", 1):
            result = run_guided([LISTING], self.post, Mock(), ask)
        self.assertEqual(result, "Cannot verify compatibility within six requests.")
        ask.assert_not_called()
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(
            run_guided(
                [LISTING], Mock(return_value=(503, {"detail": "fixture"})), Mock(), ask
            ),
            "Check failed (HTTP 503).",
        )
