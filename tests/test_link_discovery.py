"""Drive held-out unregistered product links through the same v2 HTTP app."""

import os
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from link_app import create_link_app
from link_check import (
    Document,
    LineExtractor,
    LinkService,
    Product,
    ReplacementClaim,
    Research,
    ResearchCache,
)
from link_discovery import (
    DEADLINE,
    MAX_BYTES,
    DiscoveryResearch,
    Snapshot,
    SourceCandidate,
    VariantCandidate,
)

PEDAL = "https://market.example/products/pedal"
MOUNT = "https://other-shop.example/listings/mount"
STAMP = datetime(2026, 1, 1, tzinfo=UTC)
TOKEN = "fixture-" + "l" * 40


def block(label, maker, part):
    return f"Variant: {label}\nManufacturer: {maker}\nManufacturer part number: {part}"


def document(maker, part, url, compatibility, conditions=()):
    return SourceCandidate(
        identity_text=f"Manufacturer: {maker}\nMPN: {part}",
        document=Document(
            source_url=url,
            fetched_at=STAMP,
            compatibility=compatibility,
            conditions=list(conditions),
        ),
    )


def fixture(url, products, sources):
    body = ""
    variants = []
    for key, name, maker, part in products:
        start = len(body)
        body += block(name, maker, part)
        variants.append(
            VariantCandidate(id=key, label=name, start=start, end=len(body))
        )
        body += "\n\n"
    return Snapshot(
        listing_url=url, listing_text=body, variants=variants, sources=sources
    )


def two_pedals():
    return fixture(
        PEDAL,
        [
            ("a1", "Stitch pedal, plug A", "SewNorth", "SN-A1"),
            ("a10", "Stitch pedal, plug B", "SewNorth", "SN-A10"),
        ],
        [
            document(
                "SewNorth",
                "SN-A1",
                "https://support.sewnorth.example/pedal/a1",
                "Compatible with Weave 4400\nNot compatible with Weave 4300",
            ),
            document(
                "SewNorth",
                "SN-A100",
                "https://support.sewnorth.example/pedal/a100",
                "Compatible with Weave 4400",
            ),
        ],
    )


def one_mount():
    return fixture(
        MOUNT,
        [("p7", "Pivot ceiling mount", "RayWorks", "RW-P7")],
        [
            document(
                "RayWorks",
                "RW-P7",
                "https://rayworks.example/spec/p7",
                "Lightbeam L90",
                ["Use the supplied M4 screws."],
            ),
        ],
    )


class DiscoveryRouteTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.provider = Mock()
        self.provider.discover.side_effect = lambda url, **_: (
            {
                PEDAL: two_pedals(),
                MOUNT: one_mount(),
            }[url]
            .model_dump_json()
            .encode()
        )
        self.research = DiscoveryResearch(
            self.provider,
            {
                "SewNorth": "sewnorth.example",
                "RayWorks": "rayworks.example",
            },
        )
        self.service = LinkService(
            self.research,
            LineExtractor(),
            ResearchCache(Path(temp.name) / "public.sqlite"),
        )
        env = patch.dict(
            os.environ, {"DOUBLECHECK_APP_TOKEN": TOKEN, "DOUBLECHECK_API_KEY": ""}
        )
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(
            create_link_app(self.service), client=("127.0.0.1", 52000)
        )
        self.addCleanup(self.client.close)

    def check(self, url, **fields):
        response = self.client.post(
            "/v2/check",
            json={"listing_url": url, **fields},
            headers={"Authorization": "Bearer " + TOKEN},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def use_snapshot(self, snapshot):
        self.provider.discover.side_effect = None
        self.provider.discover.return_value = snapshot.model_dump_json().encode()

    def test_unregistered_pedal_requires_variant_before_asking_model(self):
        result = self.check(PEDAL)
        self.assertEqual(result["state"], "needs_variant")
        self.assertEqual([item["id"] for item in result["choices"]], ["a1", "a10"])
        self.assertEqual(self.check(PEDAL, variant_id="a1")["state"], "needs_device")
        positive = self.check(PEDAL, variant_id="a1", device_model="Weave 4400")
        self.assertEqual(positive["verdict"], "fits")
        self.assertEqual(positive["evidence"]["quote"], "Compatible with Weave 4400")
        self.assertEqual(
            positive["evidence"]["source_url"],
            "https://support.sewnorth.example/pedal/a1",
        )
        self.assertEqual(positive["evidence"]["fetched_at"], "2026-01-01T00:00:00Z")
        excluded = self.check(PEDAL, variant_id="a1", device_model="Weave 4300")
        self.assertEqual(excluded["verdict"], "does_not_fit")
        mismatch = self.check(PEDAL, variant_id="a10", device_model="Weave 4400")
        self.assertEqual(mismatch["verdict"], "cannot_verify")
        self.assertIsNone(mismatch["evidence"])
        self.provider.discover.assert_called_once_with(
            PEDAL, timeout=DEADLINE, max_bytes=MAX_BYTES
        )

    def test_held_out_mount_fits_without_a_category_rule(self):
        pending = self.check(MOUNT, device_model="Lightbeam L90", guided=True)
        self.assertEqual(pending["state"], "needs_fact")
        self.assertEqual(
            pending["missing_fact"]["quote"], "Use the supplied M4 screws."
        )
        matching = self.check(
            MOUNT, device_model="Lightbeam L90", answers={"condition_met": True}
        )
        self.assertEqual(matching["state"], "complete")
        self.assertEqual(matching["verdict"], "fits")
        self.assertEqual(matching["evidence"]["quote"], "Lightbeam L90")
        self.assertEqual(
            matching["evidence"]["conditions"], ["Use the supplied M4 screws."]
        )
        unknown = self.check(MOUNT, device_model="Lightbeam L900")
        self.assertEqual(unknown["verdict"], "cannot_verify")
        self.provider.discover.assert_called_once_with(
            MOUNT, timeout=DEADLINE, max_bytes=MAX_BYTES
        )

    def test_discovery_cannot_supply_operator_registered_replacements(self):
        snapshot = two_pedals()
        doc = snapshot.sources[0].document
        doc.compatibility = "a1 replaces A0"
        doc.replacements = [
            ReplacementClaim(
                replacement_part="a1",
                existing_part="A0",
                quote=doc.compatibility,
                relation="supports",
            )
        ]
        self.use_snapshot(snapshot)
        result = self.check(PEDAL, variant_id="a1", answers={"part_code": "A0"})
        self.assertEqual(result["verdict"], "cannot_verify")
        self.assertIsNone(result["evidence"])

    def test_fabricated_label_and_omitted_variant_fail_closed(self):
        omitted = two_pedals()
        omitted.variants.pop()
        fabricated = two_pedals()
        fabricated.variants[0].label = "Unsupported seller claim"
        wrong_page = two_pedals()
        wrong_page.listing_url = MOUNT
        for snapshot in (omitted, fabricated, wrong_page):
            with self.subTest(snapshot=snapshot.variants):
                self.use_snapshot(snapshot)
                observed = self.check(PEDAL, device_model="Weave 4400")
                self.assertEqual(observed["state"], "complete")
                self.assertEqual(observed["verdict"], "cannot_verify")

    def test_lookalike_origin_cannot_supply_evidence(self):
        snapshot = one_mount()
        snapshot.sources[
            0
        ].document.source_url = "https://imitationrayworks.example/spec/p7"
        self.use_snapshot(snapshot)
        self.assertEqual(
            self.check(MOUNT, device_model="Lightbeam L90")["verdict"], "cannot_verify"
        )

    def test_unapproved_input_and_unauthorized_requests_never_reach_provider(self):
        result = self.client.post("/v2/check", json={"listing_url": MOUNT})
        self.assertEqual(result.status_code, 401)
        for url in ("https://127.0.0.1/private", MOUNT + "?access_token=fixture"):
            result = self.client.post(
                "/v2/check",
                json={"listing_url": url},
                headers={"Authorization": "Bearer " + TOKEN},
            )
            self.assertEqual(result.status_code, 422)
        self.provider.discover.assert_not_called()

    def test_provider_failure_clears_details_and_never_guesses(self):
        self.provider.discover.side_effect = None
        self.provider.discover.return_value = b"x" * (MAX_BYTES + 1)
        result = self.client.post(
            "/v2/check",
            json={"listing_url": MOUNT},
            headers={"Authorization": "Bearer " + TOKEN},
        )
        self.assertEqual(result.status_code, 503)
        self.assertEqual(
            result.json(), {"detail": "Manufacturer source unavailable or changed."}
        )

    def test_registered_source_fast_path_never_calls_discovery(self):
        direct = Mock()
        direct.lookup.return_value = Research(
            variants=[Product(id="p7", label="Pivot", documents=[])]
        )
        self.research.direct = direct
        self.assertEqual(self.check(MOUNT)["product"]["id"], "p7")
        self.provider.discover.assert_not_called()
