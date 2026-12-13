"""Offline HTTP tests with fixture model facts."""

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app, listing_for_extraction, provider
from checker import Facts


class ExtractionInputTests(unittest.TestCase):
    def test_sponsored_preamble_is_removed_without_rewriting_title(self):
        title = "Visit the Store\r\nMagnetic for Nebula 73\r\nPro Case"
        self.assertEqual(listing_for_extraction("Charger\nSponsored\n" + title), title)

    def test_ambiguous_product_boundary_preserves_full_input(self):
        text = "Visit the Store\nMain product\nSponsored\nAnother item"
        self.assertEqual(listing_for_extraction(text), text)


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, client=("127.0.0.1", 52000))
        self.addCleanup(self.client.close)
        self.addCleanup(app.dependency_overrides.clear)
        unset_auth = patch.dict("os.environ", {"DOUBLECHECK_REQUIRE_TOKEN": "0"})
        unset_auth.start()
        self.addCleanup(unset_auth.stop)
        os.environ.pop("DOUBLECHECK_APP_TOKEN", None)
        self.provider_calls = 0
        self.model = "Nebula 73"
        self.kind = "Case"
        self.title = "Case for " + self.model
        self.req = {
            "device_model": self.model,
            "accessory_type": self.kind,
            "listing_text": self.title,
        }
        self.facts = {
            "kind": self.kind,
            "kind_relation": "same",
            "kind_quote": self.title,
            "uncertain": False,
            "variant_state": "single",
            "variant": None,
            "selection_quote": None,
            "claims": [],
        }

        async def fixture(req):
            self.provider_calls += 1
            return Facts(**self.facts)

        app.dependency_overrides[provider] = lambda: fixture

    def claim(self, relation, device, quote, variant=None):
        self.facts["claims"].append(
            {"relation": relation, "device": device, "quote": quote, "variant": variant}
        )

    def expect(self, verdict, evidence=None):
        res = self.client.post("/check", json=self.req)
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()
        self.assertEqual((data["verdict"], data["evidence"]), (verdict, evidence))
        self.assertTrue(data["reason"])

    def test_novel_device_fit(self):
        self.claim("supports", self.model, self.title)
        self.expect("fits", self.title)

    def test_suffix(self):
        self.req["listing_text"] += " Pro"
        self.facts["kind_quote"] = self.req["listing_text"]
        self.claim("supports", self.model + " Pro", self.req["listing_text"])
        self.expect("cannot_verify")

    def test_wrong_kind(self):
        self.req["accessory_type"] = "charging cable"
        self.facts["kind_relation"] = "different"
        self.claim("supports", self.model, self.title)
        self.expect("wrong_accessory", self.title)

    def test_missing_selection(self):
        self.req["listing_text"] += "\nOptions: small, large"
        self.claim("supports", self.model, self.title)
        self.expect("cannot_verify")

    def test_selected_variant(self):
        selection = "Selected variant: Blue"
        evidence = "Blue | Fits " + self.model
        self.facts.update(
            kind_quote=self.kind,
            variant_state="selected",
            variant="Blue",
            selection_quote=selection,
        )
        self.req["listing_text"] = (
            f"{self.kind}\n{selection}\n{evidence}\nGreen | Fits only Other"
        )
        self.claim("supports", self.model, evidence, "Blue")
        self.claim("only", "Other", "Green | Fits only Other", "Green")
        self.expect("fits", evidence)

    def test_exclusion(self):
        quote = "Not compatible with " + self.model
        self.req["listing_text"] = self.kind + "\n" + quote
        self.facts["kind_quote"] = self.kind
        self.claim("excludes", self.model, quote)
        self.expect("does_not_fit", quote)

    def test_exclusive_other(self):
        quote = "Fits only Other"
        self.req["listing_text"] = self.kind + "\n" + quote
        self.facts["kind_quote"] = self.kind
        self.claim("only", "Other", quote)
        self.expect("does_not_fit", quote)

    def test_fabrication(self):
        self.claim("supports", self.model, "Fits " + self.model)
        self.expect("cannot_verify")

    def test_omitted_conflict(self):
        self.claim("supports", self.model, self.title)
        self.req["listing_text"] += "\nDoes not fit " + self.model
        self.expect("cannot_verify")

    def test_mention_only(self):
        self.facts["kind_quote"] = self.kind
        self.req["listing_text"] = self.kind + "\nCompared on " + self.model
        self.expect("cannot_verify")

    def branded_title(self, text, quote, device):
        self.req.update(accessory_type="phone case", listing_text=text)
        self.facts.update(kind="Case", kind_quote=quote)
        self.claim("supports", device, quote)

    def test_branded_title_with_adjacent_sponsored_item(self):
        title = (
            "OrbitShell Magnetic for Nebula 73 Pro Case, Silicone, Black Compatible with Magnetic Charging, Soft Microfiber\n"
            "Lining, Shockproof Drop Protection Phone Case for 73 Pro Shop's Choice"
        )
        ocr = (
            "Accessories >\nFast chargers for Nebula\nSponsored\n$2000\nOrbitShell\nVisit the Store\n"
            + title
        )
        quote = "for Nebula 73 Pro Case"
        self.branded_title(ocr, quote, "Nebula 73 Pro")
        self.req["device_model"] = "Nebula 73 Pro"
        self.expect("fits", quote)
        self.req["device_model"] = "Nebula 73"
        self.expect("cannot_verify")
        self.req["device_model"] = "Nebula 73 Pro Max"
        self.expect("cannot_verify")

    def test_explicit_store_title_with_uncertain_extraction(self):
        title = (
            "Sponsored\nCharger for Nebula\nVisit the Store\n"
            "OrbitShell Magnetic for Nebula 73 Pro Case, Silicone, Black Compatible with Magnetic Charging, Soft Microfiber\n"
            "Lining, Shockproof Drop Protection Phone Case for 73 Pro Shop's Choice\n"
            "• Recycled materials +2 more\nPopular item"
        )
        self.req.update(
            listing_text=title,
            accessory_type="phone case",
            device_model="Nebula 73 Pro",
        )
        self.facts.update(
            uncertain=True, kind_relation="unknown", variant_state="unknown"
        )
        self.expect("fits", "for Nebula 73 Pro Case")
        self.req["device_model"] = "Nebula 73"
        self.expect("cannot_verify")
        self.req["device_model"] = "Nebula 73 Pro"
        for line in (
            "Does not fit Nebula 73 Pro",
            "Options: Pro, Pro Max",
            "Case for 73 Pro Max",
        ):
            with self.subTest(line=line):
                self.req["listing_text"] = title + "\n" + line
                self.expect("cannot_verify")

    def test_title_with_repeated_shorthand_model(self):
        quote = "for Nebula 73 Pro Case"
        self.branded_title(
            "Sponsored\nCharger for Nebula 73\nVisit the Store\n"
            "Magnetic " + quote + ", Charging Standard Ready\n"
            "Protective phone case for 73 Pro",
            quote,
            "Nebula 73 Pro",
        )
        self.req["device_model"] = "Nebula 73 Pro"
        self.expect("fits", quote)

    def test_wrapped_title_returns_verbatim_evidence(self):
        quote = "for Nebula 73\n  Pro Case"
        self.branded_title("Magnetic " + quote + ", Silicone", quote, "Nebula 73 Pro")
        self.req["device_model"] = "Nebula 73 Pro"
        self.expect("fits", quote)
        self.req["device_model"] = "Nebula 73"
        self.expect("cannot_verify")

    def test_forward_title_evidence_preserves_wrapped_model_suffix(self):
        incomplete = "Case for Nebula 73"
        complete = incomplete + "\nPro"
        title = "Magnetic " + complete + ", silicone"
        self.branded_title(title, incomplete, "Nebula 73")
        self.expect("cannot_verify")
        self.facts["claims"].clear()
        self.branded_title(title, complete, "Nebula 73 Pro")
        self.req["device_model"] = "Nebula 73 Pro"
        self.expect("fits", complete)

    def test_truncated_model_before_suffix(self):
        quote = "Case for Nebula 73"
        self.branded_title("Magnetic " + quote + " Pro, Silicone", quote, self.model)
        self.expect("cannot_verify")

    def test_negation_outside_title_quote(self):
        quote = "for Nebula 73 Case"
        for text in (
            "Magnetic Not " + quote,
            "Not\n" + quote,
            quote + ", except certain versions",
        ):
            with self.subTest(text=text):
                self.facts["claims"].clear()
                self.branded_title(text, quote, self.model)
                self.expect("cannot_verify")

    def test_sponsored_title_cannot_supply_fit(self):
        quote = "for Nebula 73 Case"
        for ad in ("Sponsored\nMagnetic " + quote, "Magnetic " + quote + "\nSponsored"):
            with self.subTest(ad=ad):
                self.facts["claims"].clear()
                self.branded_title(
                    ad + "\nVisit the Store\nCase for Other", quote, self.model
                )
                self.expect("cannot_verify")

    def test_conflicting_selected_variants(self):
        selection = "Selected variant: Blue"
        evidence = "Blue | Fits " + self.model
        self.facts.update(
            kind_quote=self.kind,
            variant_state="selected",
            variant="Blue",
            selection_quote=selection,
        )
        self.req["listing_text"] = (
            f"{self.kind}\n{selection}\n{evidence}\nSelected variant: Green"
        )
        self.claim("supports", self.model, evidence, "Blue")
        self.expect("cannot_verify")

    def test_near_match_in_other_variant(self):
        selection = "Selected variant: Green"
        selected_claim = "Green | Fits " + self.model + " Pro"
        other_claim = "Blue | Fits " + self.model
        self.facts.update(
            kind_quote=self.kind,
            variant_state="selected",
            variant="Green",
            selection_quote=selection,
        )
        self.req["listing_text"] = (
            f"{self.kind}\n{selection}\n{selected_claim}\n{other_claim}"
        )
        self.claim("supports", self.model + " Pro", selected_claim, "Green")
        self.claim("supports", self.model, other_claim, "Blue")
        self.expect("cannot_verify")

    def test_shortcut_authentication(self):
        token = "test-only-" + "a" * 40
        self.claim("supports", self.model, self.title)
        with patch.dict(
            "os.environ",
            {"DOUBLECHECK_APP_TOKEN": token, "DOUBLECHECK_REQUIRE_TOKEN": "1"},
        ):
            for headers in (
                {},
                {"Authorization": "Bearer invalid"},
                {"Authorization": "Basic invalid"},
            ):
                bad = self.client.post(
                    "/check", content=b"invalid JSON", headers=headers
                )
                self.assertEqual(bad.status_code, 401)
                self.assertEqual(bad.headers["www-authenticate"], "Bearer")
            self.assertEqual(self.provider_calls, 0)
            good = self.client.post(
                "/check", json=self.req, headers={"Authorization": "Bearer " + token}
            )
            self.assertEqual(good.status_code, 200, good.text)
            self.assertEqual(good.json()["evidence"], self.title)
            self.assertEqual(good.headers["cache-control"], "no-store")

    def test_duplicate_shortcut_authorization_rejected_before_inference(self):
        token = "test-only-" + "c" * 40
        headers = [
            ("Authorization", "Bearer " + token),
            ("Authorization", "Bearer other"),
        ]
        with patch.dict(
            "os.environ",
            {"DOUBLECHECK_APP_TOKEN": token, "DOUBLECHECK_REQUIRE_TOKEN": "1"},
        ):
            for order in (headers, headers[::-1]):
                response = self.client.post("/check", json=self.req, headers=order)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["www-authenticate"], "Bearer")
        self.assertEqual(self.provider_calls, 0)

    def test_phone_mode_requires_separate_token(self):
        with patch.dict("os.environ", {"DOUBLECHECK_REQUIRE_TOKEN": "1"}):
            self.assertEqual(self.client.post("/check", json=self.req).status_code, 503)
        token = "test-only-" + "b" * 40
        with patch.dict(
            "os.environ", {"DOUBLECHECK_APP_TOKEN": token, "DOUBLECHECK_API_KEY": token}
        ):
            self.assertEqual(self.client.post("/check", json=self.req).status_code, 503)
        self.assertEqual(self.provider_calls, 0)

    def test_non_loopback_requires_token(self):
        with TestClient(app, client=("192.0.2.1", 52000)) as remote:
            self.assertEqual(remote.post("/check", json=self.req).status_code, 503)
        self.assertEqual(self.provider_calls, 0)

    def test_limits(self):
        self.req["listing_text"] = "x" * 12001
        self.assertEqual(self.client.post("/check", json=self.req).status_code, 422)
        self.assertEqual(
            self.client.post("/check", content=b"x" * 96001).status_code, 413
        )

    def test_unconfigured(self):
        app.dependency_overrides.clear()
        with patch.dict(
            "os.environ", {"DOUBLECHECK_MODEL": "", "DOUBLECHECK_BASE_URL": ""}
        ):
            self.assertEqual(self.client.post("/check", json=self.req).status_code, 503)
