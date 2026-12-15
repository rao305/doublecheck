"""Opt-in Tavily search for candidates, with independent primary-page verification."""

import http.client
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

from .checker import Strict, norm
from .link_check import Document, public_url, retrieved_now
from .link_discovery import PART, Snapshot, SourceCandidate, VariantCandidate
from .link_sources import (
    HEADINGS,
    Blocks,
    LookupUnavailable,
    SourceEntry,
    fetch_html,
    parse_document,
    section,
)

USAGE_URL = "https://api.tavily.com/usage"
SEARCH_URL = "https://api.tavily.com/search"
SEARCH_LIMIT = 32_000
LISTING_LIMIT = 1_000_000
MAX_RESULTS = 2
MAX_VARIANTS = 2
MAX_SEARCHES_PER_RUN = 20
PART_LINE = re.compile(
    r"(?:part no\. ?|(?:manufacturer part number|mpn): *)[ \t]*"
    r"([A-Za-z0-9][A-Za-z0-9._/-]{0,79})",
    re.IGNORECASE,
)
INLINE_ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+/()-]{0,79}")
INLINE_LABEL = "compatible with:"
INLINE_CONDITION = re.compile(
    r"\b(?:only|unless|except|excluding|exclude|requires?|when|if|not|without|with)\b",
    re.IGNORECASE,
)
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


def product_nodes(html: str) -> list[dict[str, object]]:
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
    return [
        node
        for node in nodes
        if isinstance(node, dict)
        and any(has_type(node, kind) for kind in ("Product", "ProductGroup"))
    ]


def has_type(node: dict[str, object], kind: str) -> bool:
    types = node.get("@type")
    return types == kind or (isinstance(types, list) and kind in types)


def products(nodes: list[dict[str, object]]) -> list[ObservedProduct]:
    leaves = []
    for node in nodes:
        if has_type(node, "Product"):
            leaves.append(node)
        else:
            variants = node.get("hasVariant")
            if not isinstance(variants, list) or not variants:
                return []
            leaves.extend(variants)
    result = []
    for node in leaves:
        if not isinstance(node, dict):
            return []
        if not has_type(node, "Product"):
            return []
        name, maker, part = node.get("name"), node.get("brand"), node.get("mpn")
        if isinstance(maker, dict):
            maker = maker.get("name")
        if not all(isinstance(value, str) for value in (name, maker, part)):
            return []
        assert (
            isinstance(name, str) and isinstance(maker, str) and isinstance(part, str)
        )
        if (
            not name.strip()
            or len(name) > 200
            or any(char in name for char in "\r\n\ufffd")
        ):
            return []
        if not BRAND.fullmatch(maker) or not PART.fullmatch("MPN: " + part):
            return []
        observed = ObservedProduct(name.strip(), maker, part)
        if observed not in result:
            result.append(observed)
        if len(result) > MAX_VARIANTS:
            return []
    return result


class DiscoveryFailure(LookupUnavailable):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def provider_failure(error: httpx.HTTPError) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return {
            401: "tavily_credentials_rejected",
            403: "tavily_credentials_rejected",
            402: "tavily_quota_or_billing",
            429: "tavily_rate_limited",
        }.get(error.response.status_code, "tavily_provider_unavailable")
    return "tavily_provider_unavailable"


def read_tavily(
    client: httpx.Client,
    method: str,
    url: str,
    deadline: float,
    body: object = None,
) -> dict[str, object]:
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise DiscoveryFailure("tavily_provider_unavailable")
    try:
        with client.stream(method, url, json=body, timeout=timeout) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes(chunk_size=8192):
                if (
                    time.monotonic() >= deadline
                    or len(data) + len(chunk) > SEARCH_LIMIT
                ):
                    raise DiscoveryFailure("tavily_provider_unavailable")
                data.extend(chunk)
        result = json.loads(data)
    except httpx.HTTPError as exc:
        raise DiscoveryFailure(provider_failure(exc)) from None
    except (ValueError, RecursionError):
        raise DiscoveryFailure("tavily_response_unverified") from None
    if not isinstance(result, dict):
        raise DiscoveryFailure("tavily_response_unverified")
    return result


def usage_category(payload: dict[str, object]) -> str:
    account = payload.get("account")
    if not isinstance(account, dict):
        return "tavily_free_plan_unverified"
    plan = account.get("current_plan")
    usage = account.get("plan_usage")
    limit = account.get("plan_limit")
    paygo_limit = account.get("paygo_limit")
    paygo_usage = account.get("paygo_usage")
    if not (
        isinstance(plan, str)
        and plan.casefold() in {"researcher", "free"}
        and type(usage) is int
        and type(limit) is int
        and usage >= 0
        and 0 < limit <= 1_000
        and type(paygo_limit) is int
        and paygo_limit == 0
        and type(paygo_usage) is int
        and paygo_usage == 0
    ):
        return "tavily_free_plan_unverified"
    key = payload.get("key")
    if isinstance(key, dict):
        key_limit, key_usage = key.get("limit"), key.get("usage")
        if (
            type(key_limit) is int
            and type(key_usage) is int
            and 0 < key_limit <= key_usage
        ):
            return "tavily_quota_exhausted"
    return "tavily_quota_exhausted" if usage >= limit else "tavily_free_eligible"


def tavily_client(key: str, transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(
        headers={"Authorization": "Bearer " + key},
        trust_env=False,
        follow_redirects=False,
        transport=transport,
    )


def check_tavily_usage(key: str, transport: httpx.BaseTransport | None = None) -> str:
    """Read only /usage and return a fixed redacted category."""
    if not key:
        return "tavily_credentials_rejected"
    try:
        with tavily_client(key, transport) as client:
            return usage_category(
                read_tavily(client, "GET", USAGE_URL, time.monotonic() + 4)
            )
    except DiscoveryFailure as exc:
        return exc.code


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

        if not self._lock.acquire(timeout=remaining()):
            raise LookupUnavailable("Tavily is busy.")
        try:
            if self._remaining <= 0:
                raise DiscoveryFailure(
                    "tavily_local_budget_exhausted",
                    "The local Tavily search limit was reached.",
                )
            with tavily_client(self._key, self._transport) as client:
                category = usage_category(
                    read_tavily(client, "GET", USAGE_URL, deadline)
                )
                if category != "tavily_free_eligible":
                    raise DiscoveryFailure(
                        category, "Tavily free credits could not be confirmed."
                    )
                self._remaining -= 1
                matches = read_tavily(
                    client, "POST", SEARCH_URL, deadline, request
                ).get("results")
            if not isinstance(matches, list) or len(matches) > MAX_RESULTS:
                raise DiscoveryFailure("tavily_response_unverified")
            return [
                match["url"]
                for match in matches
                if isinstance(match, dict) and isinstance(match.get("url"), str)
            ]
        finally:
            self._lock.release()


def free_search_allowed(account: object) -> bool:
    return usage_category({"account": account}) == "tavily_free_eligible"


def rendered_blocks(html: str) -> list[tuple[str, str]]:
    page = Blocks()
    page.feed(html)
    page.close()
    page.flush()
    return page.items


def primary_product(
    nodes: list[dict[str, object]],
    blocks: list[tuple[str, str]],
    manufacturer: str,
) -> ObservedProduct | None:
    structured = products(nodes)
    labeled_parts = {
        match[1]
        for tag, value in blocks
        if tag in {"p", "li"} and (match := PART_LINE.fullmatch(value.strip()))
    }
    if nodes:
        if len(structured) != 1:
            return None
        product = structured[0]
        return product if not labeled_parts - {product.part} else None

    # The caller has independently verified the manufacturer host and path.
    # A part label must belong to the visible primary product, not a later mention.
    titles = [index for index, (tag, _) in enumerate(blocks) if tag == "h1"]
    if len(titles) != 1 or len(labeled_parts) != 1:
        return None
    index = titles[0]
    if index + 1 >= len(blocks):
        return None
    tag, value = blocks[index + 1]
    label = PART_LINE.fullmatch(value.strip())
    title = blocks[index][1]
    if tag != "p" or label is None or not 1 <= len(title) <= 200:
        return None
    return ObservedProduct(title, manufacturer, label[1])


def inline_document(entry: SourceEntry, blocks: list[tuple[str, str]]) -> Document:
    title_index = next(
        i
        for i, (tag, value) in enumerate(blocks)
        if tag == "h1" and value == entry.expected_title
    )
    summary = []
    for tag, value in blocks[title_index + 2 :]:
        if tag in HEADINGS:
            break
        if tag == "p":
            summary.append(value.strip())
    lists = [value for value in summary if norm(value).startswith(INLINE_LABEL)]
    if len(lists) != 1 or any(
        "compatible" in norm(value) and value not in lists for value in summary
    ):
        raise LookupUnavailable("No unambiguous product compatibility summary.")
    items = [
        value.strip()
        for value in lists[0].split(":", 1)[1].strip().removesuffix(".").split(",")
    ]
    if not 1 <= len(items) <= 30 or not all(
        INLINE_ITEM.fullmatch(item) and not INLINE_CONDITION.search(item)
        for item in items
    ):
        raise LookupUnavailable("Compatibility summary is not a bounded model list.")
    requirements = []
    if entry.requirements_heading:
        requirements = [
            value
            for tag, value in section(blocks, entry.requirements_heading)
            if tag in {"p", "li"}
        ]
        if not requirements:
            raise LookupUnavailable("The required system conditions were not found.")
    return Document(
        source_url=entry.source_url,
        fetched_at=retrieved_now(),
        compatibility="\n".join(dict.fromkeys(items)),
        conditions=requirements,
    )


def fetch_listing(url: str) -> str:
    # Retailer templates may be larger than support pages. A malformed byte
    # outside an identity field must not obscure otherwise intact product data.
    return fetch_html(url, byte_limit=LISTING_LIMIT, decode_errors="replace")


class TavilyDiscovery:
    def __init__(
        self,
        policy: TavilyPolicy,
        search: Callable[[str, str, str, float], list[str]],
        fetch: Callable[[str], str] = fetch_html,
        *,
        listing_fetch: Callable[[str], str] | None = None,
    ):
        self.policy = policy
        self.search = search
        self.fetch = fetch
        self.listing_fetch = listing_fetch or fetch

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

        try:
            listing = self.listing_fetch(url)
        except (LookupUnavailable, OSError, ValueError, http.client.HTTPException):
            raise DiscoveryFailure("retailer_fetch_unavailable") from None
        observed = products(product_nodes(listing))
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
        fetch_failed = False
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
                    try:
                        page = self.fetch(source_url)
                    except (
                        LookupUnavailable,
                        OSError,
                        ValueError,
                        http.client.HTTPException,
                    ):
                        fetch_failed = True
                        continue
                    blocks = rendered_blocks(page)
                    nodes = product_nodes(page)
                    match = primary_product(nodes, blocks, name)
                    if match is None:
                        continue
                    if (norm(match.manufacturer), match.part) != (
                        norm(product.manufacturer),
                        product.part,
                    ):
                        continue
                    requirements = any(
                        tag in HEADINGS and norm(value) == "system requirements"
                        for tag, value in blocks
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
                            identity_text=proof,
                            document=parse_document(entry, page)
                            if nodes
                            else inline_document(entry, blocks),
                        )
                    )
                except (LookupUnavailable, OSError, ValueError):
                    continue
        if fetch_failed and not sources:
            raise DiscoveryFailure("manufacturer_fetch_unavailable")
        result = Snapshot(
            listing_url=url, listing_text=text, variants=variants, sources=sources
        )
        payload = result.model_dump_json().encode()
        if len(payload) > max_bytes:
            raise LookupUnavailable("Discovery response too large.")
        return payload
