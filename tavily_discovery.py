"""Opt-in Tavily search for candidates, with independent primary-page verification."""

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import httpx
from pydantic import Field, model_validator

from checker import Strict, norm
from link_check import public_url
from link_discovery import PART, Snapshot, SourceCandidate, VariantCandidate
from link_sources import (
    HEADINGS,
    Blocks,
    LookupUnavailable,
    SourceEntry,
    fetch_html,
    parse_document,
)

USAGE_URL = "https://api.tavily.com/usage"
SEARCH_URL = "https://api.tavily.com/search"
SEARCH_LIMIT = 32_000
MAX_RESULTS = 2
MAX_VARIANTS = 2
MAX_SEARCHES_PER_RUN = 20
BRAND = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .&-]{0,79}")


class PublicPath(Strict):
    host: str
    prefix: str = Field(min_length=2, max_length=150)

    def allows(self, url: str) -> bool:
        parsed = urlsplit(url)
        return parsed.hostname == self.host and parsed.path.startswith(self.prefix)


class TavilyPolicy(Strict):
    retailer_paths: list[PublicPath] = Field(min_length=1, max_length=20)
    manufacturers: dict[str, PublicPath] = Field(min_length=1, max_length=32)
    max_searches: int = Field(default=10, ge=1, le=MAX_SEARCHES_PER_RUN)

    @model_validator(mode="after")
    def validate_origins(self) -> "TavilyPolicy":
        keys = {norm(name) for name in self.manufacturers}
        if len(keys) != len(self.manufacturers):
            raise ValueError("Duplicate manufacturer names.")
        if any(not BRAND.fullmatch(name) for name in self.manufacturers):
            raise ValueError("Invalid manufacturer name.")
        for scope in [*self.retailer_paths, *self.manufacturers.values()]:
            prefix_url = "https://" + scope.host + scope.prefix
            if (
                not scope.prefix.startswith("/")
                or not scope.prefix.endswith("/")
                or public_url(prefix_url) != prefix_url
                or urlsplit(prefix_url).hostname != scope.host
            ):
                raise ValueError(
                    "Use a canonical public product path prefix ending in a slash."
                )
        return self

    @property
    def domains(self) -> dict[str, str]:
        return {name: scope.host for name, scope in self.manufacturers.items()}


def read_policy(path: Path) -> TavilyPolicy:
    with path.open("rb") as file:
        content = file.read(32_001)
    if len(content) > 32_000:
        raise ValueError("Tavily policy exceeds the size limit.")
    return TavilyPolicy.model_validate_json(content)


@dataclass(frozen=True)
class ObservedProduct:
    name: str
    manufacturer: str
    part: str


class ProductMarkup(HTMLParser):
    """Read only inline structured product data. External references are never expanded."""

    def __init__(self) -> None:
        super().__init__()
        self.active = False
        self.size = 0
        self.raw: list[str] = []
        self.objects: list[object] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self.active = True
            self.raw.clear()
            self.size = 0

    def handle_data(self, data: str) -> None:
        if self.active:
            self.size += len(data)
            if self.size <= 40_000:
                self.raw.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "script" or not self.active:
            return
        self.active = False
        if self.size <= 40_000 and len(self.objects) < 16:
            try:
                self.objects.append(json.loads("".join(self.raw)))
            except (ValueError, RecursionError):
                pass
        self.raw.clear()


def products(html: str) -> list[ObservedProduct]:
    parser = ProductMarkup()
    parser.feed(html)
    parser.close()
    nodes = [
        node
        for root in parser.objects
        for node in (root if isinstance(root, list) else [root])
    ]
    nodes += [
        child
        for node in nodes
        if isinstance(node, dict) and isinstance(node.get("@graph"), list)
        for child in node["@graph"]
    ]
    leaves = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        types = node.get("@type")
        types = types if isinstance(types, list) else [types]
        if "Product" in types:
            leaves.append(node)
        elif "ProductGroup" in types:
            variants = node.get("hasVariant")
            if not isinstance(variants, list) or not variants:
                return []
            leaves.extend(variants)
    result = []
    for node in leaves:
        if not isinstance(node, dict):
            return []
        types = node.get("@type")
        if types != "Product" and not (isinstance(types, list) and "Product" in types):
            return []
        name, maker, part = node.get("name"), node.get("brand"), node.get("mpn")
        if isinstance(maker, dict):
            maker = maker.get("name")
        if not all(isinstance(value, str) for value in (name, maker, part)):
            return []
        assert (
            isinstance(name, str) and isinstance(maker, str) and isinstance(part, str)
        )
        if not name.strip() or len(name) > 200 or any(char in name for char in "\r\n"):
            return []
        if not BRAND.fullmatch(maker) or not PART.fullmatch("MPN: " + part):
            return []
        observed = ObservedProduct(name.strip(), maker, part)
        if observed not in result:
            result.append(observed)
        if len(result) > MAX_VARIANTS:
            return []
    return result


class TavilySearch:
    """A hard-coded API destination and bounded, basic search requests only."""

    def __init__(
        self, key: str, budget: int, transport: httpx.BaseTransport | None = None
    ):
        self._key = key
        self._remaining = budget
        self._lock = Lock()
        self._transport = transport

    def __call__(
        self, manufacturer: str, part: str, domain: str, timeout: float
    ) -> list[str]:
        request = {
            "query": f"{manufacturer} {part}",
            "search_depth": "basic",
            "auto_parameters": False,
            "max_results": MAX_RESULTS,
            "include_domains": [domain],
            "include_domains_mode": "restrict",
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }
        deadline = time.monotonic() + timeout

        def remaining() -> float:
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise LookupUnavailable("Tavily deadline exceeded.")
            return seconds

        def read(
            client: httpx.Client, method: str, url: str, body: object = None
        ) -> dict[str, object]:
            with client.stream(method, url, json=body, timeout=remaining()) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=8192):
                    remaining()
                    if len(data) + len(chunk) > SEARCH_LIMIT:
                        raise LookupUnavailable("Tavily response too large.")
                    data.extend(chunk)
            payload = json.loads(data)
            if not isinstance(payload, dict):
                raise LookupUnavailable("Invalid Tavily response.")
            return payload

        if not self._lock.acquire(timeout=remaining()):
            raise LookupUnavailable("Tavily is busy.")
        try:
            if self._remaining <= 0:
                raise LookupUnavailable("The local Tavily search limit was reached.")
            with httpx.Client(
                headers={"Authorization": "Bearer " + self._key},
                trust_env=False,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                account = read(client, "GET", USAGE_URL).get("account")
                if not free_search_allowed(account):
                    raise LookupUnavailable(
                        "Tavily free credits could not be confirmed."
                    )
                self._remaining -= 1
                matches = read(client, "POST", SEARCH_URL, request).get("results")
            if not isinstance(matches, list) or len(matches) > MAX_RESULTS:
                raise LookupUnavailable("Invalid search result count.")
            return [
                match["url"]
                for match in matches
                if isinstance(match, dict) and isinstance(match.get("url"), str)
            ]
        except (httpx.HTTPError, ValueError, RecursionError):
            raise LookupUnavailable("Tavily search unavailable.") from None
        finally:
            self._lock.release()


def free_search_allowed(account: object) -> bool:
    if not isinstance(account, dict):
        return False
    plan = account.get("current_plan")
    usage = account.get("plan_usage")
    limit = account.get("plan_limit")
    paygo_limit = account.get("paygo_limit")
    paygo_usage = account.get("paygo_usage")
    return (
        isinstance(plan, str)
        and plan.casefold() in {"researcher", "free"}
        and type(usage) is int
        and type(limit) is int
        and 0 <= usage < limit <= 1_000
        and type(paygo_limit) is int
        and paygo_limit == 0
        and type(paygo_usage) is int
        and paygo_usage == 0
    )


def rendered_blocks(html: str) -> list[tuple[str, str]]:
    page = Blocks()
    page.feed(html)
    page.close()
    page.flush()
    return page.items


class TavilyDiscovery:
    def __init__(
        self,
        policy: TavilyPolicy,
        search: Callable[[str, str, str, float], list[str]],
        fetch: Callable[[str], str] = fetch_html,
    ):
        self.policy = policy
        self.search = search
        self.fetch = fetch

    def discover(
        self, listing_url: str, *, timeout: float, max_bytes: int
    ) -> bytes | None:
        url = public_url(listing_url)
        if not any(scope.allows(url) for scope in self.policy.retailer_paths):
            return None
        deadline = time.monotonic() + timeout

        def remaining() -> float:
            left = deadline - time.monotonic()
            if left <= 0:
                raise LookupUnavailable("Discovery deadline exceeded.")
            return min(left, 3.0)

        listing = self.fetch(url)
        observed = products(listing)
        titles = {norm(value) for tag, value in rendered_blocks(listing) if tag == "h1"}
        if len(titles) != 1 or not titles & {
            norm(product.name) for product in observed
        }:
            return None
        authority = {
            norm(name): (name, domain)
            for name, domain in self.policy.manufacturers.items()
        }
        text = ""
        variants = []
        sources = []
        for index, product in enumerate(observed, start=1):
            identity_text = f"Manufacturer: {product.manufacturer}\nMPN: {product.part}"
            start = len(text)
            text += f"Product: {product.name}\n{identity_text}"
            variant_id = f"variant-{index}"
            variants.append(
                VariantCandidate(
                    id=variant_id, label=product.name, start=start, end=len(text)
                )
            )
            text += "\n"
            approved = authority.get(norm(product.manufacturer))
            if approved is None:
                continue
            name, scope = approved
            for source_url in dict.fromkeys(
                self.search(name, product.part, scope.host, remaining())[:MAX_RESULTS]
            ):
                try:
                    if public_url(source_url) != source_url or not scope.allows(
                        source_url
                    ):
                        continue
                    remaining()
                    page = self.fetch(source_url)
                    primary = products(page)
                    if len(primary) != 1:
                        continue
                    match = primary[0]
                    if (norm(match.manufacturer), match.part) != (
                        norm(product.manufacturer),
                        product.part,
                    ):
                        continue
                    requirements = any(
                        tag in HEADINGS and norm(value) == "system requirements"
                        for tag, value in rendered_blocks(page)
                    )
                    proof = (
                        "Manufacturer: " + match.manufacturer + "\nMPN: " + match.part
                    )
                    entry = SourceEntry(
                        id=variant_id,
                        label=product.name,
                        source_url=source_url,
                        expected_title=match.name,
                        requirements_heading="System Requirements"
                        if requirements
                        else None,
                    )
                    sources.append(
                        SourceCandidate(
                            identity_text=proof, document=parse_document(entry, page)
                        )
                    )
                except (LookupUnavailable, OSError, ValueError):
                    continue
        result = Snapshot(
            listing_url=url, listing_text=text, variants=variants, sources=sources
        )
        payload = result.model_dump_json().encode()
        if len(payload) > max_bytes:
            raise LookupUnavailable("Discovery response too large.")
        return payload
