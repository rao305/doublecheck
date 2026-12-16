"""Link-first research contract and deterministic evidence verification."""

import re
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urlsplit

from pydantic import AwareDatetime, Field, StrictBool, ValidationError, model_validator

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


def registered_source_url(value: str, query_key: str | None = None) -> str:
    """Validate one explicitly registered numeric article selector."""
    if query_key is None:
        return public_url(value)
    base, _, query = value.partition("?")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}", query_key) or not re.fullmatch(
        re.escape(query_key) + r"=[0-9]{1,20}", query
    ):
        raise ValueError("Use the registered numeric source selector.")
    return public_url(base) + "?" + query


def evidence_url(value: str) -> str:
    """Validate an authenticated answer's citation for display only."""
    _, separator, query = value.partition("?")
    return registered_source_url(value, query.partition("=")[0] if separator else None)


Target = Literal["device_model", "component_model", "part_code"]
FactKind = Literal[
    "device_model", "component_model", "part_code", "intended_use", "condition_met"
]


class LinkAnswers(Strict):
    component_model: str | None = Field(default=None, min_length=1, max_length=160)
    part_code: str | None = Field(default=None, min_length=1, max_length=160)
    intended_use: str | None = Field(default=None, min_length=1, max_length=160)
    condition_met: StrictBool | None = None


class LinkRequest(Strict):
    listing_url: str = Field(max_length=2048)
    variant_id: str | None = Field(default=None, min_length=1, max_length=80)
    device_model: str | None = Field(default=None, min_length=1, max_length=160)
    guided: StrictBool = False
    answers: LinkAnswers = Field(default_factory=LinkAnswers)

    @model_validator(mode="after")
    def check_answers(self) -> "LinkRequest":
        if any(
            isinstance(value, str) and not value.strip()
            for value in self.answers.model_dump().values()
        ):
            raise ValueError("Answers cannot be blank.")
        return self


PART_CODE = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$"


class ReplacementClaim(Strict):
    replacement_part: str = Field(pattern=PART_CODE)
    existing_part: str = Field(pattern=PART_CODE)
    relation: Literal["supports", "excludes"]
    quote: str = Field(min_length=1, max_length=500)
    condition: str | None = Field(default=None, min_length=1, max_length=400)

    @model_validator(mode="after")
    def check_claim(self) -> "ReplacementClaim":
        codes = {
            code.rstrip(".").casefold()
            for code in re.findall(r"[A-Za-z0-9._-]+", self.quote)
        }
        if (
            self.replacement_part.casefold() == self.existing_part.casefold()
            or not {self.replacement_part.casefold(), self.existing_part.casefold()}
            <= codes
            or (
                self.condition is not None
                and (not self.condition.strip() or self.condition not in self.quote)
            )
        ):
            raise ValueError(
                "Directional evidence must name both exact parts and its qualifier."
            )
        return self


class Document(Strict):
    source_url: str = Field(max_length=2048)
    fetched_at: AwareDatetime
    compatibility: str = Field(max_length=12000)
    source_query_key: str | None = Field(default=None, max_length=32)
    replacements: list[ReplacementClaim] = Field(default_factory=list, max_length=8)
    # Rows from the verified manufacturer requirements section.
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
                if (
                    registered_source_url(doc.source_url, doc.source_query_key)
                    != doc.source_url
                ):
                    raise ValueError("Source URL is not canonical.")
                if any(
                    not condition.strip() or len(condition) > 400
                    for condition in doc.conditions
                ):
                    raise ValueError("Invalid source condition.")
                if any(
                    claim.replacement_part.casefold() != product.id.casefold()
                    or unique_span(doc.compatibility, claim.quote) is None
                    for claim in doc.replacements
                ):
                    raise ValueError(
                        "Replacement proof does not match the exact variant and source."
                    )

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


class MissingFact(Strict):
    kind: FactKind
    source_url: str
    quote: str
    component: str | None = None


class LinkResult(Strict):
    state: Literal["needs_variant", "needs_device", "needs_fact", "complete"]
    product: Choice | None = None
    choices: list[Choice] = Field(default_factory=list)
    question: str | None = None
    missing_fact: MissingFact | None = None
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


QUESTION: dict[FactKind, str] = {
    "device_model": "What is the full device model?",
    "component_model": "What is the exact model printed on the component?",
    "part_code": "What is the exact code on the part you are replacing?",
    "intended_use": "What will you use it for?",
    "condition_met": "Does your setup meet the quoted requirement?",
}
TARGET_LABELS: dict[str, Target] = {
    "device model": "device_model",
    "component model": "component_model",
    "existing part code": "part_code",
}


@dataclass(frozen=True)
class Guidance:
    target: Target
    target_evidence: MissingFact | None
    intended_use: tuple[str, MissingFact] | None
    condition_quotes: tuple[str, ...]
    source_url: str

    def signature(self) -> tuple[Target, str, str, tuple[str, ...]]:
        component = self.target_evidence.component if self.target_evidence else None
        return (
            self.target,
            norm(component or ""),
            norm(self.intended_use[0]) if self.intended_use else "",
            tuple(sorted(norm(quote) for quote in self.condition_quotes)),
        )


def document_guidance(doc: Document) -> Guidance | None:
    target: Target = "device_model"
    scope = None
    intended_use = None
    condition_quotes = []
    for quote in doc.conditions:
        label, sep, value = quote.partition(":")
        label, value = norm(label), value.strip()
        if sep and label == "compatibility applies to":
            selected = TARGET_LABELS.get(norm(value))
            component = re.fullmatch(
                r"component model \(([A-Za-z][A-Za-z0-9 -]{0,59})\)",
                value,
                flags=re.IGNORECASE,
            )
            if component:
                selected = "component_model"
            if selected is None or scope is not None:
                return None
            target = selected
            scope = MissingFact(
                kind=target,
                source_url=doc.source_url,
                quote=quote,
                component=component[1].strip() if component else None,
            )
        elif sep and label == "supported use":
            if (
                not value
                or intended_use is not None
                or re.search(
                    r"\b(?:only|unless|except|when|without|requires?|not)\b",
                    value,
                    flags=re.IGNORECASE,
                )
            ):
                return None
            intended_use = (
                value,
                MissingFact(
                    kind="intended_use", source_url=doc.source_url, quote=quote
                ),
            )
        else:
            if sep and label == "required condition" and not value:
                return None
            condition_quotes.append(quote)
    return Guidance(
        target, scope, intended_use, tuple(condition_quotes), doc.source_url
    )


def product_guidance(product: Product) -> Guidance | None:
    guidance = None
    for doc in product.documents:
        if not doc.compatibility.strip():
            continue
        observed = document_guidance(doc)
        if observed is None or (
            guidance is not None and guidance.signature() != observed.signature()
        ):
            return None
        if guidance is None:
            guidance = observed
    return guidance


def statement(
    device: str, quote: str, target: Target = "device_model"
) -> Literal["supports", "excludes"] | None:
    """Interpret whole lines from a provider-verified Compatibility section."""
    device, quote = norm(device), norm(quote)
    if not device:
        return None
    if target == "part_code":
        if quote == "replaces " + device:
            return "supports"
        if quote == "does not replace " + device:
            return "excludes"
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
            guidance = document_guidance(doc)
            if guidance is None:
                continue
            prefixes = (
                r"^(?:does not replace|replaces)\s+"
                if guidance.target == "part_code"
                else r"^(?:not compatible with|does not fit|compatible with|fits)\s+"
            )
            for quote in doc.compatibility.splitlines():
                device = re.sub(
                    prefixes,
                    "",
                    quote,
                    flags=re.IGNORECASE,
                )
                relation = statement(device, quote, guidance.target)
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
    product: Product,
    device: str,
    candidates: list[Candidate],
    target: Target = "device_model",
) -> Evidence | None:
    """Accept proof only when all recognized source lines agree and one is proposed."""
    if len(candidates) > 240:
        return None
    matches = [
        (doc, quote, relation)
        for doc in product.documents
        for quote in doc.compatibility.splitlines()
        if (relation := statement(device, quote, target))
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


def check_replacement(
    product: Product, choice: Choice, request: LinkRequest
) -> LinkResult:
    unknown = LinkResult(
        state="complete",
        product=choice,
        verdict="cannot_verify",
        reason="No unambiguous replacement claim for the supplied parts and conditions.",
    )
    claims = [(doc, claim) for doc in product.documents for claim in doc.replacements]
    if any(doc.conditions or not doc.replacements for doc in product.documents):
        return unknown
    answer = request.answers.part_code
    if answer is None and request.guided:
        doc, claim = claims[0]
        return LinkResult(
            state="needs_fact",
            product=choice,
            question=QUESTION["part_code"],
            missing_fact=MissingFact(
                kind="part_code", source_url=doc.source_url, quote=claim.quote
            ),
        )
    if answer is None:
        return unknown
    matches = [
        (doc, claim)
        for doc, claim in claims
        if claim.existing_part.casefold() == answer.strip().casefold()
    ]
    if len(matches) != 1:
        return unknown
    doc, claim = matches[0]
    if claim.condition and request.answers.condition_met is not True:
        if not request.guided or request.answers.condition_met is not None:
            return unknown
        return LinkResult(
            state="needs_fact",
            product=choice,
            question="Does this manufacturer condition apply to your setup?",
            missing_fact=MissingFact(
                kind="condition_met", source_url=doc.source_url, quote=claim.condition
            ),
        )
    return LinkResult(
        state="complete",
        product=choice,
        verdict="fits" if claim.relation == "supports" else "does_not_fit",
        evidence=Evidence(
            source_url=doc.source_url,
            fetched_at=doc.fetched_at,
            quote=claim.quote,
            conditions=[claim.condition] if claim.condition else [],
        ),
        reason="Manufacturer states this replacement direction for the supplied parts.",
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
        if any(doc.replacements for doc in product.documents):
            return check_replacement(product, choice, request)
        if not any(doc.compatibility.strip() for doc in product.documents):
            return LinkResult(
                state="complete",
                product=choice,
                verdict="cannot_verify",
                reason="No manufacturer compatibility evidence.",
            )
        guidance = product_guidance(product)
        if guidance is None:
            return LinkResult(
                state="complete",
                product=choice,
                verdict="cannot_verify",
                reason="Manufacturer sources disagree about the applicable compatibility facts.",
            )
        if guidance.intended_use:
            required, proof = guidance.intended_use
            answer = request.answers.intended_use
            if answer is None and request.guided:
                return LinkResult(
                    state="needs_fact",
                    product=choice,
                    question=QUESTION["intended_use"],
                    missing_fact=proof,
                )
            if answer is None or norm(answer) != norm(required):
                return LinkResult(
                    state="complete",
                    product=choice,
                    verdict="cannot_verify",
                    reason="The applicable manufacturer requirement was not established.",
                )

        target = guidance.target
        if target != "device_model":
            requested = getattr(request.answers, target)
            if not requested:
                if request.guided and guidance.target_evidence is not None:
                    return LinkResult(
                        state="needs_fact",
                        product=choice,
                        question=(
                            f"What is the exact model of your {guidance.target_evidence.component}?"
                            if guidance.target_evidence.component
                            else QUESTION[target]
                        ),
                        missing_fact=guidance.target_evidence,
                    )
                return LinkResult(
                    state="complete",
                    product=choice,
                    verdict="cannot_verify",
                    reason="The manufacturer's compatibility list requires a different identifier.",
                )
            device = requested.strip()
        if not device:
            device_evidence = guidance.target_evidence
            if request.guided and device_evidence is None:
                device_evidence = next(
                    (
                        MissingFact(
                            kind="device_model", source_url=doc.source_url, quote=row
                        )
                        for doc in product.documents
                        for row in doc.compatibility.splitlines()
                        if row.strip() and len(row) <= 500
                    ),
                    None,
                )
            return LinkResult(
                state="needs_device",
                product=choice,
                question=QUESTION["device_model"],
                missing_fact=device_evidence if request.guided else None,
            )
        evidence = verify(product, device, self.extractor.candidates(product), target)
        if evidence is None:
            return LinkResult(
                state="complete",
                product=choice,
                verdict="cannot_verify",
                reason="No unambiguous manufacturer statement for that exact model.",
            )
        if guidance.condition_quotes and request.answers.condition_met is not True:
            if request.guided and request.answers.condition_met is None:
                question = QUESTION["condition_met"]
                if len(guidance.condition_quotes) > 1:
                    question = (
                        "Does your setup meet all of these requirements?\n"
                        + "\n".join(f"• {quote}" for quote in guidance.condition_quotes)
                    )
                return LinkResult(
                    state="needs_fact",
                    product=choice,
                    question=question,
                    missing_fact=MissingFact(
                        kind="condition_met",
                        source_url=guidance.source_url,
                        quote=guidance.condition_quotes[0],
                    ),
                )
            return LinkResult(
                state="complete",
                product=choice,
                verdict="cannot_verify",
                reason="The applicable manufacturer requirement was not established.",
            )
        excluded = statement(device, evidence.quote, target) == "excludes"
        return LinkResult(
            state="complete",
            product=choice,
            evidence=evidence,
            verdict="does_not_fit" if excluded else "fits",
            reason="Manufacturer explicitly excludes the supplied identifier."
            if excluded
            else "Manufacturer supports the supplied identifier with any listed conditions.",
        )


def retrieved_now() -> datetime:
    return datetime.now(UTC)
