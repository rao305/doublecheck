"""Link-first research contract and deterministic evidence verification."""

import re
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urlsplit

from pydantic import AwareDatetime, Field, ValidationError, model_validator

from .checker import Strict, norm, unique_span


def public_url(value: str) -> str:
    """Accept an HTTPS origin and path without credentials or tracking data."""
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?:/[a-zA-Z0-9._~/-]*)?", value):
        raise ValueError("Use a plain HTTPS product URL without query or fragment.")
    url = urlsplit(value)
    hostname = url.hostname or ""
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", hostname):
        raise ValueError("Use a DNS hostname.")
    if hostname.endswith((".localhost", ".local", ".internal", ".onion")):
        raise ValueError("Use a public hostname.")
    path = url.path or "/"
    if "//" in path or {"..", "."}.intersection(path.split("/")):
        raise ValueError("Use a canonical product path.")
    return "https://" + hostname + path


class LinkRequest(Strict):
    listing_url: str = Field(max_length=2048)
    variant_id: str | None = Field(default=None, min_length=1, max_length=80)
    device_model: str | None = Field(default=None, min_length=1, max_length=160)


class Document(Strict):
    source_url: str = Field(max_length=2048)
    fetched_at: AwareDatetime
    compatibility: str = Field(max_length=12000)
    conditions: list[str] = Field(default_factory=list, max_length=8)


class Product(Strict):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=200)
    documents: list[Document] = Field(max_length=6)


class Research(Strict):
    variants: list[Product] = Field(max_length=8)

    @model_validator(mode="after")
    def check_scope(self) -> "Research":
        if len({product.id for product in self.variants}) != len(self.variants):
            raise ValueError("Duplicate variant ID.")
        for product in self.variants:
            for doc in product.documents:
                if public_url(doc.source_url) != doc.source_url:
                    raise ValueError("Source URL is not canonical.")
                if any(
                    not condition.strip() or len(condition) > 400
                    for condition in doc.conditions
                ):
                    raise ValueError("Invalid source condition.")
        return self


class Candidate(Strict):
    variant_id: str
    source_url: str
    quote: str = Field(min_length=1, max_length=500)
    device: str = Field(min_length=1, max_length=160)
    relation: Literal["supports", "excludes"]


class Evidence(Strict):
    source_url: str
    quote: str
    fetched_at: AwareDatetime
    conditions: list[str]


class Choice(Strict):
    id: str
    label: str


class LinkResult(Strict):
    state: Literal["needs_variant", "needs_device", "complete"]
    product: Choice | None = None
    choices: list[Choice] = Field(default_factory=list)
    question: str | None = None
    verdict: Literal["fits", "does_not_fit", "cannot_verify"] | None = None
    evidence: Evidence | None = None
    reason: str | None = None


class ResearchProvider(Protocol):
    def lookup(self, listing_url: str) -> Research:
        """Return manufacturer-scoped public evidence for a canonical listing URL."""
        ...


class Extractor(Protocol):
    def candidates(self, product: Product) -> list[Candidate]:
        """Propose facts from source text without deciding fit."""
        ...


def statement(device: str, quote: str) -> Literal["supports", "excludes"] | None:
    """Interpret whole lines from a provider-verified Compatibility section."""
    device, quote = norm(device), norm(quote)
    if not device:
        return None
    if quote in {device, "compatible with " + device, "fits " + device}:
        return "supports"
    if quote in {"not compatible with " + device, "does not fit " + device}:
        return "excludes"
    return None


class LineExtractor:
    """Extract literal entries for the initial slice; a model adapter can implement the same interface."""

    def candidates(self, product: Product) -> list[Candidate]:
        result: list[Candidate] = []
        for doc in product.documents:
            for quote in doc.compatibility.splitlines():
                device = re.sub(
                    r"^(?:not compatible with|does not fit|compatible with|fits)\s+",
                    "",
                    quote,
                    flags=re.IGNORECASE,
                )
                relation = statement(device, quote)
                if relation and 1 <= len(device) <= 160 and len(quote) <= 500:
                    result.append(
                        Candidate(
                            variant_id=product.id,
                            source_url=doc.source_url,
                            quote=quote,
                            device=device,
                            relation=relation,
                        )
                    )
                if len(result) == 240:
                    return result
        return result


def verify(
    product: Product, device: str, candidates: list[Candidate]
) -> Evidence | None:
    """Accept proof only when all recognized source lines agree and one is proposed."""
    if len(candidates) > 240:
        return None
    matches = [
        (doc, quote, relation)
        for doc in product.documents
        for quote in doc.compatibility.splitlines()
        if (relation := statement(device, quote))
    ]
    if len({relation for _, _, relation in matches}) != 1:
        return None
    for doc, quote, relation in matches:
        if unique_span(doc.compatibility, quote) is None:
            continue
        if any(
            fact.variant_id == product.id
            and fact.source_url == doc.source_url
            and norm(fact.device) == norm(device)
            and fact.quote == quote
            and fact.relation == relation
            for fact in candidates
        ):
            return Evidence(
                source_url=doc.source_url,
                quote=quote,
                fetched_at=doc.fetched_at,
                conditions=doc.conditions,
            )
    return None


class ResearchCache:
    """Store only public research. Device questions and verdicts are never cached."""

    def __init__(self, path: Path, ttl: int = 3600):
        if ttl <= 0:
            raise ValueError("Cache TTL must be positive.")
        self.path = path
        self.ttl = ttl

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=2)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS research (url TEXT PRIMARY KEY, expires REAL, body TEXT)"
        )
        return connection

    def get(self, url: str) -> Research | None:
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT body FROM research WHERE url = ? AND expires > ?",
                (url, time.time()),
            ).fetchone()
        if row:
            try:
                return Research.model_validate_json(row[0])
            except ValidationError:
                return None
        return None

    def put(self, url: str, research: Research) -> None:
        now = time.time()
        with closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM research WHERE expires <= ?", (now,))
            connection.execute(
                "INSERT OR REPLACE INTO research VALUES (?, ?, ?)",
                (url, now + self.ttl, research.model_dump_json()),
            )
            connection.execute(
                "DELETE FROM research WHERE url IN (SELECT url FROM research ORDER BY expires DESC LIMIT -1 OFFSET 128)"
            )


class LinkService:
    def __init__(
        self,
        provider: ResearchProvider,
        extractor: Extractor,
        cache: ResearchCache | None = None,
    ):
        self.provider = provider
        self.extractor = extractor
        self.cache = cache

    def check(self, request: LinkRequest) -> LinkResult:
        url = public_url(request.listing_url)
        device = (request.device_model or "").strip()
        if request.device_model is not None and not device:
            raise ValueError("Device model cannot be blank.")
        research = self.cache.get(url) if self.cache else None
        if research is None:
            research = self.provider.lookup(url)
            if self.cache and research.variants:
                self.cache.put(url, research)
        if not research.variants:
            return LinkResult(
                state="complete",
                verdict="cannot_verify",
                reason="No trusted product match.",
            )
        selected = [p for p in research.variants if request.variant_id == p.id]
        if len(research.variants) == 1 and request.variant_id is None:
            selected = research.variants
        if len(selected) != 1:
            return LinkResult(
                state="needs_variant",
                question="Which exact listing variant did you select?",
                choices=[Choice(id=p.id, label=p.label) for p in research.variants],
            )
        product = selected[0]
        choice = Choice(id=product.id, label=product.label)
        if not any(doc.compatibility.strip() for doc in product.documents):
            return LinkResult(
                state="complete",
                product=choice,
                verdict="cannot_verify",
                reason="No manufacturer compatibility evidence.",
            )
        if not device:
            return LinkResult(
                state="needs_device",
                product=choice,
                question="What is the full device model?",
            )
        evidence = verify(product, device, self.extractor.candidates(product))
        if evidence is None:
            return LinkResult(
                state="complete",
                product=choice,
                verdict="cannot_verify",
                reason="No unambiguous manufacturer statement for that exact model.",
            )
        excluded = statement(device, evidence.quote) == "excludes"
        return LinkResult(
            state="complete",
            product=choice,
            evidence=evidence,
            verdict="does_not_fit" if excluded else "fits",
            reason="Manufacturer explicitly excludes this model."
            if excluded
            else "Manufacturer lists this model; any listed conditions still apply.",
        )


def retrieved_now() -> datetime:
    return datetime.now(UTC)
