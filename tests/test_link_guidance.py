"""Held-out synthetic source structures exercise the authenticated v2 API."""

import os
import unittest
from datetime import UTC, datetime
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from link_app import create_link_app
from link_check import Document, LineExtractor, LinkService, Product, Research

LISTING = "https://shop.example/products/demo"
SOURCE = "https://maker.example/support/product"
TOKEN = "test-only-" + "x" * 40


def document(compatibility, *conditions, url=SOURCE):
    return Document(
        source_url=url,
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
        compatibility=compatibility,
        conditions=list(conditions),
    )


class GuidedLinkCases(unittest.TestCase):
    def setUp(self):
        self.provider = Mock()
        runtime = patch.dict(os.environ, {"DOUBLECHECK_APP_TOKEN": TOKEN})
        runtime.start()
        self.addCleanup(runtime.stop)
        self.client = TestClient(
            create_link_app(LinkService(self.provider, LineExtractor())),
            client=("127.0.0.1", 51000),
        )
        self.addCleanup(self.client.close)

    def research(self, *docs):
        self.provider.lookup.return_value = Research(
            variants=[
                Product(id="selected", label="Selected product", documents=list(docs))
            ]
        )

    def check(self, **fields):
        response = self.client.post(
            "/v2/check",
            json={"listing_url": LISTING, **fields},
            headers={"Authorization": "Bearer " + TOKEN},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assert_question(self, result, kind, quote, state="needs_fact"):
        self.assertEqual(result["state"], state)
        self.assertEqual(result["missing_fact"]["kind"], kind)
        self.assertEqual(result["missing_fact"]["quote"], quote)
        self.assertEqual(result["missing_fact"]["source_url"], SOURCE)
        self.assertIsNone(result["verdict"])
        self.assertIsNone(result["evidence"])

    def assert_abstention(self, result):
        self.assertEqual(result["state"], "complete")
        self.assertEqual(result["verdict"], "cannot_verify")
        self.assertIsNone(result["evidence"])

    def test_directional_replacement_asks_for_the_existing_part_code(self):
        scope = "Compatibility applies to: existing part code"
        self.research(document("Replaces Aqua AX-1", scope))
        self.assert_question(self.check(guided=True), "part_code", scope)
        fit = self.check(guided=True, answers={"part_code": "Aqua AX-1"})
        self.assertEqual(fit["verdict"], "fits")
        self.assertEqual(fit["evidence"]["quote"], "Replaces Aqua AX-1")
        # Seeing a replacement claim does not make the reverse substitution true.
        self.research(document("Replaces Aqua AX-0", scope))
        self.assert_abstention(
            self.check(guided=True, answers={"part_code": "Aqua AX-2"})
        )
        self.assert_abstention(self.check(device_model="Aqua AX-0"))

    def test_supported_use_asks_before_requesting_device_model(self):
        scope = "Supported use: saving captures"
        self.research(document("Compatible with Arcadia Q2", scope))
        self.assert_question(self.check(guided=True), "intended_use", scope)
        self.assert_abstention(
            self.check(
                guided=True,
                device_model="Arcadia Q2",
                answers={"intended_use": "running software"},
            )
        )
        self.assert_question(
            self.check(guided=True, answers={"intended_use": "saving captures"}),
            "device_model",
            "Compatible with Arcadia Q2",
            state="needs_device",
        )
        fit = self.check(
            guided=True,
            device_model="Arcadia Q2",
            answers={"intended_use": "saving captures"},
        )
        self.assertEqual(fit["verdict"], "fits")
        self.assertEqual(fit["evidence"]["quote"], "Compatible with Arcadia Q2")
        self.assertEqual(fit["evidence"]["conditions"], [scope])

    def test_component_scope_does_not_use_host_model_as_component(self):
        scope = "Compatibility applies to: component model (collection dock)"
        self.research(document("Fits Base D4", scope))
        prompt = self.check(guided=True, device_model="Broom R20")
        self.assert_question(prompt, "component_model", scope)
        self.assertEqual(
            prompt["question"], "What is the exact model of your collection dock?"
        )
        fit = self.check(
            guided=True,
            device_model="Broom R20",
            answers={"component_model": "Base D4"},
        )
        self.assertEqual(fit["verdict"], "fits")
        self.assertEqual(fit["evidence"]["quote"], "Fits Base D4")
        self.assert_abstention(
            self.check(
                guided=True,
                device_model="Base D4",
                answers={"component_model": "Base D40"},
            )
        )

    def test_unsatisfied_conflicting_or_unspecified_requirements_abstain(self):
        condition = "Required condition: external power supply connected"
        self.research(document("Fits Relay R2", condition))
        self.assert_question(
            self.check(guided=True, device_model="Relay R2"), "condition_met", condition
        )
        self.assert_abstention(
            self.check(
                guided=True, device_model="Relay R2", answers={"condition_met": False}
            )
        )
        fit = self.check(
            guided=True, device_model="Relay R2", answers={"condition_met": True}
        )
        self.assertEqual(fit["verdict"], "fits")
        self.assertEqual(fit["evidence"]["conditions"], [condition])
        self.research(
            document("Fits Relay R2", condition),
            document("Fits Relay R2", url=SOURCE + "-other"),
        )
        self.assert_abstention(
            self.check(
                guided=True, device_model="Relay R2", answers={"condition_met": True}
            )
        )

    def test_verified_requirements_need_confirmation_before_fit(self):
        for conditions in (
            ("Firmware 2.0 or later",),
            ("Input: 45 W at 20 V",),
            ("Firmware 2.0 or later", "Requires external power"),
        ):
            with self.subTest(conditions=conditions):
                self.research(document("Fits Relay R2", *conditions))
                waiting = self.check()
                self.assertEqual(waiting["state"], "needs_device")
                self.assertIsNone(waiting["missing_fact"])
                prompt = self.check(guided=True, device_model="Relay R2")
                self.assert_question(prompt, "condition_met", conditions[0])
                if len(conditions) > 1:
                    for quote in conditions:
                        self.assertIn(quote, prompt["question"])
                for guided in (True, False):
                    self.assert_abstention(
                        self.check(
                            guided=guided,
                            device_model="Relay R2",
                            answers={"condition_met": False},
                        )
                    )
                    fit = self.check(
                        guided=guided,
                        device_model="Relay R2",
                        answers={"condition_met": True},
                    )
                    self.assertEqual(fit["verdict"], "fits")
                    self.assertEqual(fit["evidence"]["quote"], "Fits Relay R2")
                    self.assertEqual(fit["evidence"]["conditions"], list(conditions))
                    self.assertEqual(fit["evidence"]["source_url"], SOURCE)
                self.assert_abstention(self.check(device_model="Relay R2"))
                self.assert_abstention(
                    self.check(guided=True, device_model="Relay R20")
                )

    def test_no_required_condition_preserves_exact_device_fit(self):
        self.research(document("Fits Relay R2"))
        self.assertEqual(self.check(device_model="Relay R2")["verdict"], "fits")
