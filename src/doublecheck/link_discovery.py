"""Bounded discovery of public listing evidence, separate from compatibility judgment."""

import re
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from typing import Protocol
from urllib.parse import urlsplit

from pydantic import Field

from .checker import Strict, norm
from .link_check import Document, Product, Research, ResearchProvider, public_url
from .link_sources import LookupUnavailable

MAX_BYTES = 128_000
DEADLINE = 6.0
POOL = ThreadPoolExecutor(max_workers=2)
CAPACITY = BoundedSemaphore(2)
PART = re.compile(
    r"(?:manufacturer part number|mpn):[ \t]*([A-Za-z0-9][A-Za-z0-9._/-]{0,79})[ \t]*",
    re.IGNORECASE,
)
PART_LABEL = re.compile(r"(?:manufacturer part number|mpn):", re.IGNORECASE)
MANUFACTURER = re.compile(r"manufacturer:[ \t]*([^\r\n]{1,100})", re.IGNORECASE)


class VariantCandidate(Strict):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    label: str = Field(min_length=1, max_length=200)
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class SourceCandidate(Strict):
    identity_text: str = Field(min_length=1, max_length=3000)
    document: Document


class Snapshot(Strict):
    listing_url: str = Field(max_length=2048)
    listing_text: str = Field(max_length=24000)
    variants: list[VariantCandidate] = Field(max_length=8)
    sources: list[SourceCandidate] = Field(max_length=12)


class DiscoveryProvider(Protocol):
    def discover(
        self, listing_url: str, *, timeout: float, max_bytes: int
    ) -> bytes | None:
        """Return raw public observations. The provider must bound collection and fetch only approved public origins."""
        ...


def identity(text: str) -> tuple[str, str] | None:
    lines = [line.strip() for line in text.splitlines()]
    makers = [
        norm(match[1]) for line in lines if (match := MANUFACTURER.fullmatch(line))
    ]
    parts = [match[1] for line in lines if (match := PART.fullmatch(line))]
    if (
        len(makers) != 1
        or not makers[0]
        or len(parts) != 1
        or sum(bool(PART_LABEL.match(line)) for line in lines) != 1
    ):
        return None
    return makers[0], parts[0]


def variant_identities(
    snapshot: Snapshot,
) -> list[tuple[VariantCandidate, tuple[str, str]]] | None:
    text = snapshot.listing_text
    if len({variant.id for variant in snapshot.variants}) != len(snapshot.variants):
        return None
    covered_parts = 0
    results = []
    last_end = 0
    for variant in sorted(snapshot.variants, key=lambda v: v.start):
        start, end = variant.start, variant.end
        if (
            start < last_end
            or not start < end <= len(text)
            or (start and text[start - 1] != "\n")
            or (end < len(text) and text[end] not in "\r\n" and text[end - 1] != "\n")
        ):
            return None
        block = text[start:end]
        expected_labels = {
            "variant: " + norm(variant.label),
            "product: " + norm(variant.label),
        }
        if sum(norm(line) in expected_labels for line in block.splitlines()) != 1:
            return None
        proof = identity(block)
        if proof is None:
            return None
        results.append((variant, proof))
        covered_parts += 1
        last_end = end

    # An omitted product reference means the adapter did not account for every
    # observed variant. It must not turn a multi-variant listing into a single fit.
    if covered_parts != sum(
        bool(PART_LABEL.match(line.strip())) for line in text.splitlines()
    ):
        return None
    if len({key for _, key in results}) != len(results):
        return None
    return results


def verify_snapshot(
    snapshot: Snapshot, listing_url: str, origins: dict[str, str]
) -> Research:
    if snapshot.listing_url != listing_url:
        return Research(variants=[])
    variants = variant_identities(snapshot)
    if not variants:
        return Research(variants=[])
    indexed: dict[tuple[str, str], list[Document]] = {}
    for candidate in snapshot.sources:
        key = identity(candidate.identity_text)
        if (
            key is None
            or key[0] not in origins
            or candidate.document.replacements
            or candidate.document.source_query_key is not None
        ):
            continue
        url = candidate.document.source_url
        try:
            canonical = public_url(url)
        except ValueError:
            continue
        domain = origins[key[0]]
        host = urlsplit(canonical).hostname or ""
        if canonical == url and (host == domain or host.endswith("." + domain)):
            indexed.setdefault(key, []).append(candidate.document)
    return Research(
        variants=[
            Product(
                id=variant.id,
                label=variant.label,
                documents=indexed.get(key, [])
                if len(indexed.get(key, [])) <= 6
                else [],
            )
            for variant, key in variants
        ]
    )


class DiscoveryResearch:
    """Maps unknown links through an explicit provider, with an optional direct-source fast path."""

    def __init__(
        self,
        provider: DiscoveryProvider,
        manufacturer_origins: dict[str, str],
        direct: ResearchProvider | None = None,
    ):
        self.provider = provider
        self.direct = direct
        self.origins: dict[str, str] = {}
        for manufacturer, domain in manufacturer_origins.items():
            key = norm(manufacturer)
            if (
                not key
                or key in self.origins
                or public_url("https://" + domain) != "https://" + domain + "/"
            ):
                raise ValueError("Invalid or duplicate manufacturer origin.")
            self.origins[key] = domain

    def lookup(self, listing_url: str) -> Research:
        listing_url = public_url(listing_url)
        if self.direct:
            known = self.direct.lookup(listing_url)
            if known.variants:
                return known
        if not CAPACITY.acquire(blocking=False):
            raise LookupUnavailable("Discovery capacity is busy.")
        try:
            future = POOL.submit(
                self.provider.discover,
                listing_url,
                timeout=DEADLINE,
                max_bytes=MAX_BYTES,
            )
        except RuntimeError:
            CAPACITY.release()
            raise LookupUnavailable("Discovery is unavailable.") from None
        future.add_done_callback(lambda _: CAPACITY.release())
        try:
            raw = future.result(timeout=DEADLINE)
            if raw is None:
                return Research(variants=[])
            if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
                raise ValueError("Invalid discovery response size.")
            return verify_snapshot(
                Snapshot.model_validate_json(raw), listing_url, self.origins
            )
        except (OSError, ValueError):
            raise LookupUnavailable("Discovery data could not be verified.") from None
