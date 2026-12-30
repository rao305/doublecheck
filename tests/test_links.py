"""Exercise the v2 route with public synthetic manufacturer facts."""

import os
import sqlite3
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from checker import Check, Facts, decide
from link_app import app, link_service
from link_check import (
    Candidate,
    Document,
    LineExtractor,
    LinkService,
    Product,
    Research,
    ResearchCache,
)

CASE = "https://shop.example/p/woven"
REMOTE = "https://shop.example/p/orbit"
STAMP = datetime(2026, 1, 1, tzinfo=UTC)
TOKEN = "test-only-" + "a" * 38


def product(identity, label, listing):
    return Product(
        id=identity,
        label=label,
        documents=[
            Document(
                source_url="https://maker.example/p/" + identity,
                fetched_at=STAMP,
                compatibility=listing,
                conditions=["Firmware 2.0 or later"] if identity == "orbit" else [],
            )
        ],
    )


class FixtureProvider:
    def __init__(self):
        self.calls = []

    def lookup(self, url):
        self.calls.append(url)
        return Research(
            variants={
                CASE: [
                    product(
                        "woven-pro",
                        "Woven Case Pro",
                        "Compatible with Nova 21 Pro\nNot compatible with Nova 20",
                    ),
                    product("woven-mini", "Woven Case Mini", "Nova 21 Mini"),
                ],
                REMOTE: [
                    product("orbit", "Orbit Projector Remote", "ArcBeam P7\nArcBeam P9")
                ],
            }.get(url, [])
        )


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache_path = Path(self.temp.name) / "public.sqlite"
        self.provider = FixtureProvider()
        self.service = LinkService(
            self.provider, LineExtractor(), ResearchCache(self.cache_path)
        )
        app.dependency_overrides[link_service] = lambda: self.service
        self.addCleanup(app.dependency_overrides.clear)
        env = patch.dict(
            os.environ, {"DOUBLECHECK_APP_TOKEN": TOKEN, "DOUBLECHECK_API_KEY": ""}
        )
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app, client=("127.0.0.1", 50000))
        self.addCleanup(self.client.close)
        self.headers = {"Authorization": "Bearer " + TOKEN}

    def request(self, url, **extra):
        response = self.client.post(
            "/v2/check", json={"listing_url": url, **extra}, headers=self.headers
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return response.json()

    def test_variant_then_device_and_cache_has_no_device(self):
        first = self.request(CASE)
        self.assertEqual(first["state"], "needs_variant")
        self.assertEqual(
            [p["id"] for p in first["choices"]], ["woven-pro", "woven-mini"]
        )
        selected = self.request(CASE, variant_id="woven-pro")
        self.assertEqual(selected["state"], "needs_device")
        data = self.request(CASE, variant_id="woven-pro", device_model="Nova 21 Pro")
        self.assertEqual(data["verdict"], "fits")
        self.assertEqual(data["evidence"]["quote"], "Compatible with Nova 21 Pro")
        self.assertEqual(
            data["evidence"]["source_url"], "https://maker.example/p/woven-pro"
        )
        self.assertEqual(data["evidence"]["fetched_at"], "2026-01-01T00:00:00Z")
        unknown = self.request(
            CASE, variant_id="woven-pro", device_model="Private notebook model"
        )
        self.assertEqual(unknown["verdict"], "cannot_verify")
        self.assertIsNone(unknown["evidence"])
        with closing(sqlite3.connect(self.cache_path)) as conn, conn:
            snapshot = str(conn.execute("SELECT * FROM research").fetchall())
        self.assertNotIn("Private notebook model", snapshot)
        self.assertEqual(self.provider.calls, [CASE])

    def test_empty_compatibility_completes_without_asking_for_device(self):
        sleeve = product("sleeve", "Linen Sleeve", "")
        research = Research(variants=[sleeve])
        with patch.object(self.provider, "lookup", return_value=research):
            data = self.request("https://shop.example/p/sleeve")

        self.assertEqual(data["product"]["id"], sleeve.id)
        self.assertEqual(data["state"], "complete")
        self.assertEqual(data["verdict"], "cannot_verify")
        self.assertIsNone(data["evidence"])
        self.assertIsNone(data["question"])
        self.assertIsNone(data["missing_fact"])

    def test_bare_model_code_does_not_match_longer_code(self):
        url = "https://shop.example/p/keypad"
        keypad = product("keypad", "Synthetic Keypad", "KX42")
        research = Research(variants=[keypad])
        with patch.object(self.provider, "lookup", return_value=research) as lookup:
            exact = self.request(url, device_model="KX42")
            longer = self.request(url, device_model="KX420")

        self.assertEqual(exact["state"], "complete")
        self.assertEqual(exact["verdict"], "fits")
        self.assertEqual(exact["evidence"]["quote"], "KX42")
        self.assertEqual(
            exact["evidence"]["source_url"], "https://maker.example/p/keypad"
        )
        self.assertEqual(longer["state"], "complete")
        self.assertEqual(longer["verdict"], "cannot_verify")
        self.assertIsNone(longer["evidence"])
        lookup.assert_called_once_with(url)

    def test_explicit_exclusion_and_wrong_variant(self):
        excluded = self.request(CASE, variant_id="woven-pro", device_model="Nova 20")
        self.assertEqual(excluded["verdict"], "does_not_fit")
        self.assertEqual(excluded["evidence"]["quote"], "Not compatible with Nova 20")
        wrong = self.request(CASE, variant_id="woven-mini", device_model="Nova 21 Pro")
        self.assertEqual(wrong["verdict"], "cannot_verify")
        self.assertIsNone(wrong["evidence"])

    def test_held_out_accessory_and_v1_baseline(self):
        cases = [
            (CASE, "woven-pro", "Nova 21 Pro", "case", "Case"),
            (REMOTE, "orbit", "ArcBeam P7", "remote", "Remote"),
        ]
        for url, variant, device, accessory, kind in cases:
            with self.subTest(accessory=accessory):
                v1 = decide(
                    Check(
                        device_model=device,
                        accessory_type=accessory,
                        listing_text=f"Product type: {kind}\nDesigned for home use",
                    ),
                    Facts(
                        kind=kind,
                        kind_relation="same",
                        kind_quote=f"Product type: {kind}",
                        variant_state="single",
                        variant=None,
                        selection_quote=None,
                        uncertain=False,
                        claims=[],
                    ),
                )
                self.assertEqual(v1.verdict, "cannot_verify")
                answers = {"condition_met": True} if accessory == "remote" else {}
                v2 = self.request(
                    url, variant_id=variant, device_model=device, answers=answers
                )
                self.assertEqual(v2["verdict"], "fits")
                self.assertIn(device, v2["evidence"]["quote"])
        self.assertEqual(v2["evidence"]["conditions"], ["Firmware 2.0 or later"])

    def test_auth_and_rejected_private_urls_never_research(self):
        for url in (
            "http://shop.example/p/woven",
            "https://127.0.0.1/x",
            "https://host.local/x",
            CASE + "?secret=value",
            "https://alice@shop.example/x",
            CASE + "/../x",
        ):
            result = self.client.post(
                "/v2/check", json={"listing_url": url}, headers=self.headers
            )
            self.assertEqual(result.status_code, 422)
        unauth = self.client.post("/v2/check", json={"listing_url": CASE})
        self.assertEqual(unauth.status_code, 401)
        self.assertEqual(self.provider.calls, [])
        self.assertFalse(self.cache_path.exists())

    def test_untrusted_candidate_and_omitted_conflict_abstain(self):
        class Forged:
            def candidates(self, p):
                return [
                    Candidate(
                        variant_id=p.id,
                        source_url=p.documents[0].source_url,
                        quote="Fits ArcBeam P7",
                        device="ArcBeam P7",
                        relation="supports",
                    )
                ]

        self.service.extractor = Forged()
        self.assertEqual(
            self.request(REMOTE, device_model="ArcBeam P7")["verdict"], "cannot_verify"
        )

        class SkipsExclusion:
            def candidates(self, p):
                return [
                    Candidate(
                        variant_id=p.id,
                        source_url=p.documents[0].source_url,
                        quote="ArcBeam P7",
                        device="ArcBeam P7",
                        relation="supports",
                    )
                ]

        self.service.extractor = SkipsExclusion()
        with (
            patch.object(
                self.provider,
                "lookup",
                return_value=Research(
                    variants=[
                        product(
                            "orbit",
                            "Orbit Remote",
                            "ArcBeam P7\nNot compatible with ArcBeam P7",
                        )
                    ]
                ),
            ),
            patch.object(self.service, "cache", None),
        ):
            self.assertEqual(
                self.request(REMOTE, device_model="ArcBeam P7")["verdict"],
                "cannot_verify",
            )

    def test_expiry_refreshes(self):
        self.request(REMOTE, device_model="ArcBeam P7")
        with closing(sqlite3.connect(self.cache_path)) as conn, conn:
            conn.execute("UPDATE research SET expires=0")
        self.request(REMOTE, device_model="ArcBeam P7")
        self.assertEqual(self.provider.calls, [REMOTE, REMOTE])
