"""Offline Tavily discovery tests with independent public-page fixtures."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient

from link_app import app, configured_service, create_link_app
from link_check import LineExtractor, LinkService, ResearchCache
from link_discovery import DiscoveryResearch
from link_sources import LookupUnavailable
from tavily_discovery import (
    SEARCH_LIMIT,
    DiscoveryFailure,
    TavilyDiscovery,
    TavilyPolicy,
    TavilySearch,
    check_tavily_usage,
)

LISTING = "https://store.example/products/tap"
MAKER = "https://support.maker.example/specs/rt1"
LOOKALIKE = "https://support.maker.example.invalid/specs/rt1"
TOKEN = "offline-" + "x" * 40
PROVIDER_KEY = "fixture-service-value"
USAGE = {
    "current_plan": "Researcher",
    "plan_usage": 0,
    "plan_limit": 1000,
    "paygo_usage": 0,
    "paygo_limit": 0,
}


def page(part="RT-1", model="Meter R8"):
    structured = json.dumps(
        {
            "@type": "Product",
            "name": "Test Coupler",
            "brand": {"@type": "Brand", "name": "Maker Works"},
            "mpn": part,
        }
    )
    return (
        f'<script type="application/ld+json">{structured}</script>'
        f"<h1>Test Coupler</h1><h2>Compatibility</h2><ul><li>{model}</li></ul>"
    )


def policy():
    return TavilyPolicy.model_validate(
        {
            "retailer_paths": [{"host": "store.example", "prefix": "/products/"}],
            "manufacturers": {
                "Maker Works": {"host": "support.maker.example", "prefix": "/specs/"}
            },
            "max_searches": 2,
        }
    )


class TavilyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "research.sqlite"
        auth = patch.dict(
            os.environ, {"DOUBLECHECK_APP_TOKEN": TOKEN, "DOUBLECHECK_API_KEY": ""}
        )
        auth.start()
        self.addCleanup(auth.stop)
        self.fetch = Mock(side_effect=lambda url: {LISTING: page(), MAKER: page()}[url])
        self.calls = []
        self.results = [LOOKALIKE, MAKER]
        self.usage_requests = []

        def handler(request):
            if request.method == "GET":
                self.usage_requests.append(request)
                return httpx.Response(200, json={"account": USAGE})
            self.calls.append(request)
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"url": url, "content": "Untrusted search snippet."}
                        for url in self.results
                    ]
                },
            )

        self.search = TavilySearch(
            PROVIDER_KEY, policy().max_searches, httpx.MockTransport(handler)
        )
        adapter = TavilyDiscovery(policy(), self.search, self.fetch)
        research = DiscoveryResearch(adapter, policy().domains)
        self.client = TestClient(
            create_link_app(
                LinkService(research, LineExtractor(), ResearchCache(self.cache))
            ),
            client=("127.0.0.1", 51000),
        )
        self.addCleanup(self.client.close)

    def check(self, listing=LISTING, **fields):
        return self.client.post(
            "/v2/check",
            json={"listing_url": listing, **fields},
            headers={"Authorization": "Bearer " + TOKEN},
        )

    def test_unregistered_link_searches_only_public_identity_and_caches_verified_evidence(
        self,
    ):
        denied = self.client.post("/v2/check", json={"listing_url": LISTING})
        self.assertEqual(denied.status_code, 401)
        self.fetch.assert_not_called()
        first = self.check()
        self.assertEqual(first.json()["state"], "needs_device")
        match = self.check(device_model="Meter R8")
        self.assertEqual(match.status_code, 200, match.text)
        self.assertEqual(match.json()["verdict"], "fits")
        self.assertEqual(match.json()["evidence"]["quote"], "Meter R8")
        self.assertEqual(match.json()["evidence"]["source_url"], MAKER)
        self.assertEqual(
            self.check(device_model="Different private device").json()["verdict"],
            "cannot_verify",
        )
        self.assertEqual(
            [call.args[0] for call in self.fetch.call_args_list], [LISTING, MAKER]
        )
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.usage_requests), 1)
        usage_request = self.usage_requests[0]
        self.assertEqual(str(usage_request.url), "https://api.tavily.com/usage")
        self.assertEqual(usage_request.content, b"")
        req = self.calls[0]
        self.assertEqual(str(req.url), "https://api.tavily.com/search")
        body = json.loads(req.content)
        self.assertEqual(body["query"], "Maker Works RT-1")
        self.assertEqual(body["include_domains"], ["support.maker.example"])
        self.assertEqual(body["search_depth"], "basic")
        self.assertFalse(body["auto_parameters"])
        self.assertFalse(body["include_raw_content"])

    def test_visible_primary_part_and_model_list(self):
        primary = (
            "<h1>Manufacturer Coupler</h1><p>Part no. RT-1</p>"
            "<p>Compatible with: Meter R8, Meter R9.</p>"
            "<h2>System Requirements</h2><p>Firmware 2.0 or later</p>"
            "<h2>Compatible with:</h2><ul><li>Different device</li></ul>"
        )
        self.fetch.side_effect = lambda url: page() if url == LISTING else primary
        waiting = self.check(device_model="Meter R8", guided=True).json()
        self.assertEqual(waiting["state"], "needs_fact")
        self.assertEqual(waiting["missing_fact"]["quote"], "Firmware 2.0 or later")
        match = self.check(
            device_model="Meter R8", answers={"condition_met": True}
        ).json()
        self.assertEqual(match["verdict"], "fits")
        self.assertEqual(match["evidence"]["quote"], "Meter R8")
        self.assertEqual(match["evidence"]["conditions"], ["Firmware 2.0 or later"])
        self.assertEqual(
            self.check(device_model="Different device").json()["verdict"],
            "cannot_verify",
        )

    def test_incidental_conflicting_or_incomplete_manufacturer_identity_abstains(self):
        title = "<h1>Manufacturer Coupler</h1>"
        part = "<p>Part no. RT-1</p>"
        evidence = "<p>Compatible with: Meter R8, Meter R9.</p>"
        self.client.app.state.research_service.cache = None
        for primary in (
            title + "<h2>Related Products</h2>" + part + evidence,
            title + "<p>Replacement for Part no. RT-1</p>" + evidence,
            title + part + evidence + "<p>MPN: RT-10</p>",
            title + part + evidence + "<p>Not compatible with: Meter R8.</p>",
            title + part + "<p>Compatible with: Meter R8, except older units.</p>",
            title + "<p>Part no. RT-10</p>" + evidence,
            '<script type="application/ld+json">{"@type":"Product"}</script>'
            + title
            + part
            + evidence,
        ):
            with self.subTest(primary=primary):
                pages = {LISTING: page(), MAKER: primary}
                self.fetch.side_effect = pages.__getitem__
                self.client.app.state.research_service.provider = DiscoveryResearch(
                    TavilyDiscovery(
                        policy(),
                        lambda maker, part, domain, timeout: [MAKER],
                        self.fetch,
                    ),
                    policy().domains,
                )
                data = self.check(device_model="Meter R8").json()
                self.assertEqual(data["verdict"], "cannot_verify")
                self.assertIsNone(data["evidence"])

    def test_search_snippet_cannot_override_wrong_primary_part(self):
        self.fetch.side_effect = lambda url: page() if url == LISTING else page("RT-10")
        verdict = self.check(device_model="Meter R8").json()
        self.assertEqual(verdict["verdict"], "cannot_verify")
        self.assertIsNone(verdict["evidence"])

    def test_urls_outside_public_paths_and_private_query_are_not_fetched(self):
        for url in (
            "https://store.example/account/tap",
            "https://other.example/products/tap",
        ):
            self.assertEqual(
                self.check(url, device_model="Meter R8").json()["verdict"],
                "cannot_verify",
            )
        self.assertEqual(self.check(LISTING + "?token=private").status_code, 422)
        self.fetch.assert_not_called()
        self.assertFalse(self.calls)

    def test_search_result_outside_manufacturer_public_path_is_not_fetched(self):
        self.results = ["https://support.maker.example/account/rt1"]
        self.assertEqual(
            self.check(device_model="Meter R8").json()["verdict"], "cannot_verify"
        )
        self.fetch.assert_called_once_with(LISTING)

    def test_no_seller_sku_fallback_or_unapproved_manufacturer_search(self):
        self.fetch.side_effect = None
        for content in (
            page().replace('"mpn"', '"sku"'),
            page().replace("<h1>Test Coupler</h1>", "<h1>Sign in</h1>"),
            page().replace("Maker Works", "Unapproved Works"),
        ):
            self.fetch.return_value = content
            self.client.app.state.research_service.cache = None
            result = self.check(device_model="Meter R8").json()
            self.assertEqual(result["verdict"], "cannot_verify")
        self.assertFalse(self.calls)

    def test_fixed_search_budget_response_cap_and_no_redirect(self):
        for reply in (
            httpx.Response(302, headers={"Location": "http://127.0.0.1/"}),
            httpx.Response(200, content=b"x" * (SEARCH_LIMIT + 1)),
        ):
            handler = Mock(
                side_effect=[
                    httpx.Response(200, json={"account": USAGE}),
                    reply,
                ]
            )
            search = TavilySearch(PROVIDER_KEY, 1, httpx.MockTransport(handler))
            with self.assertRaises(LookupUnavailable):
                search("Maker Works", "RT-1", "support.maker.example", 2)
            with self.assertRaisesRegex(LookupUnavailable, "local Tavily search limit"):
                search("Maker Works", "RT-1", "support.maker.example", 2)
            self.assertEqual(
                [call.args[0].method for call in handler.call_args_list],
                ["GET", "POST"],
            )

    def test_search_requires_confirmed_free_plan_without_paygo_and_remaining_credits(
        self,
    ):
        for account in (
            {**USAGE, "current_plan": "Bootstrap"},
            {**USAGE, "paygo_limit": 1000},
            {**USAGE, "plan_usage": 1000},
            {**USAGE, "paygo_limit": None},
            None,
        ):
            handler = Mock(return_value=httpx.Response(200, json={"account": account}))
            search = TavilySearch(PROVIDER_KEY, 1, httpx.MockTransport(handler))
            with self.assertRaisesRegex(LookupUnavailable, "free credits"):
                search("Maker Works", "RT-1", "support.maker.example", 2)
            handler.assert_called_once()
            self.assertEqual(handler.call_args.args[0].method, "GET")

    def test_usage_diagnostic_only_gets_usage_and_reports_redacted_categories(self):
        cases = (
            (200, {"account": USAGE}, "tavily_free_eligible"),
            (200, {"account": {**USAGE, "plan_usage": 1000}}, "tavily_quota_exhausted"),
            (
                200,
                {"account": {**USAGE, "paygo_limit": None}},
                "tavily_free_plan_unverified",
            ),
            (
                200,
                {"account": USAGE, "key": {"limit": 10, "usage": 10}},
                "tavily_quota_exhausted",
            ),
            (
                401,
                {"detail": "private fixture diagnostics"},
                "tavily_credentials_rejected",
            ),
            (429, {"detail": "private fixture diagnostics"}, "tavily_rate_limited"),
            (
                502,
                {"detail": "private fixture diagnostics"},
                "tavily_provider_unavailable",
            ),
        )
        for status, body, expected in cases:
            with self.subTest(category=expected):
                handler = Mock(return_value=httpx.Response(status, json=body))
                result = check_tavily_usage(PROVIDER_KEY, httpx.MockTransport(handler))
                self.assertEqual(result, expected)
                handler.assert_called_once()
                request = handler.call_args.args[0]
                self.assertEqual(request.method, "GET")
                self.assertEqual(str(request.url), "https://api.tavily.com/usage")
                self.assertEqual(request.content, b"")

    def test_authenticated_api_reports_only_safe_failure_categories(self):
        def failure(*args, **kwargs):
            raise DiscoveryFailure(
                "tavily_credentials_rejected", "private fixture error"
            )

        handler = Mock(side_effect=failure)
        adapter = TavilyDiscovery(policy(), handler, self.fetch)
        self.client.app.state.research_service.provider = DiscoveryResearch(
            adapter, policy().domains
        )
        denied = self.client.post("/v2/check", json={"listing_url": LISTING})
        self.assertEqual(denied.status_code, 401)
        handler.assert_not_called()
        response = self.check(device_model="Meter R8")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "tavily_credentials_rejected"})

    def test_approved_fetch_errors_identify_retailer_or_manufacturer(self):
        for missing, expected in (
            (LISTING, "retailer_fetch_unavailable"),
            (MAKER, "manufacturer_fetch_unavailable"),
        ):
            with self.subTest(missing=missing):
                pages = {LISTING: page(), MAKER: page()}

                def fetch(url, missing=missing, pages=pages):
                    if url == missing:
                        raise OSError("private network error")
                    return pages[url]

                self.fetch.side_effect = fetch
                response = self.check(device_model="Meter R8")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json(), {"detail": expected})

    def test_runtime_requires_separate_key_and_free_confirmation(self):
        config = self.cache.with_suffix(".json")
        config.write_text(policy().model_dump_json(), encoding="utf-8")
        configured_service.cache_clear()
        self.addCleanup(configured_service.cache_clear)
        with (
            patch.dict(
                os.environ,
                {
                    "DOUBLECHECK_TAVILY_POLICY": str(config),
                    "DOUBLECHECK_RESEARCH_CACHE": str(self.cache),
                    "DOUBLECHECK_TAVILY_FREE_PLAN": "0",
                    "TAVILY_API_KEY": PROVIDER_KEY,
                },
            ),
            TestClient(app, client=("127.0.0.1", 52000)) as default,
        ):
            req = {"listing_url": LISTING}
            auth = {"Authorization": "Bearer " + TOKEN}
            self.assertEqual(
                default.post("/v2/check", json=req, headers=auth).status_code, 503
            )
            with patch.dict(
                os.environ,
                {"DOUBLECHECK_TAVILY_FREE_PLAN": "1", "TAVILY_API_KEY": TOKEN},
            ):
                self.assertEqual(
                    default.post("/v2/check", json=req, headers=auth).status_code, 503
                )
            with patch.dict(
                os.environ, {"DOUBLECHECK_TAVILY_FREE_PLAN": "1", "TAVILY_API_KEY": ""}
            ):
                self.assertEqual(
                    default.post("/v2/check", json=req, headers=auth).status_code, 503
                )
