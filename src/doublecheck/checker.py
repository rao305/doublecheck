"""Evidence validation and conservative compatibility decisions."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Check(Strict):
    device_model: str = Field(min_length=1, max_length=160)
    accessory_type: str = Field(min_length=1, max_length=100)
    listing_text: str = Field(min_length=1, max_length=12000)


class Claim(Strict):
    relation: Literal["supports", "excludes", "only"]
    device: str = Field(min_length=1, max_length=160)
    quote: str = Field(min_length=1, max_length=600)
    variant: str | None


class Facts(Strict):
    kind: str
    kind_relation: Literal["same", "different", "unknown"]
    kind_quote: str
    variant_state: Literal["single", "selected", "unknown"]
    variant: str | None
    selection_quote: str | None
    uncertain: bool
    claims: list[Claim] = Field(max_length=50)


class Result(Strict):
    verdict: Literal["fits", "does_not_fit", "wrong_accessory", "cannot_verify"]
    reason: str
    evidence: str | None


def unknown(
    reason: str = "No unambiguous, applicable compatibility statement was verified.",
) -> Result:
    return Result(verdict="cannot_verify", reason=reason, evidence=None)


def norm(s: str) -> str:
    return " ".join(s.casefold().split())


def unique_span(text: str, quote: str | None) -> tuple[int, int] | None:
    if not quote:
        return None
    start = text.find(quote)
    if start < 0 or text.find(quote, start + 1) >= 0:
        return None
    return start, start + len(quote)


# Product-title evidence is narrower than a general compatibility phrase.
# The accessory or punctuation must delimit the complete model name.
_TITLE_CONTEXT_RISK = re.compile(
    r"\b(?:not|no|never|except|excluding|without|incompatible|unless|if|but|only|maybe)\b"
)
_AD_LABEL = re.compile(r"(?im)^\s*(?:sponsored|advertisement|ad)\s*$")
_PRODUCT_BOUNDARY = re.compile(r"(?im)^\s*(?:visit the store|product type:[^\n]+)\s*$")


def risky_title_context(text: str, span: tuple[int, int]) -> bool:
    start, end = span
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    # Check the complete surrounding lines so a short quote cannot hide negation.
    if _TITLE_CONTEXT_RISK.search(norm(text[line_start:line_end])):
        return True
    previous_line = text[:line_start].rstrip().rsplit("\n", 1)[-1]
    if re.search(
        r"\b(?:not|no|never|except|excluding|without|incompatible)\s*:?$",
        norm(previous_line),
    ):
        return True
    return advertising_context(text, span)


def advertising_context(text: str, span: tuple[int, int]) -> bool:
    start, end = span
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    before, after = text[:line_start], text[line_end:]
    last_boundary = max(
        (m.end() for m in _PRODUCT_BOUNDARY.finditer(before)), default=0
    )
    next_boundary = _PRODUCT_BOUNDARY.search(after)
    after = after[: next_boundary.start()] if next_boundary else after
    return bool(_AD_LABEL.search(before[last_boundary:]) or _AD_LABEL.search(after))


def title_evidence(
    text: str, quote: str, span: tuple[int, int], kind: str, device: str
) -> bool:
    phrase = re.compile(
        rf"(?<!\w)(?:(?P<model_at_end>{re.escape(kind)} for {re.escape(device)})|"
        rf"for {re.escape(device)} {re.escape(kind)})(?=$|[,.;:!?()\[\]])"
    )
    candidate = phrase.search(norm(quote))
    if not candidate or risky_title_context(text, span):
        return False
    # Verify the same occurrence against its actual continuation, not the
    # artificial boundary created by stopping the quote mid-model or mid-word.
    start, end = span
    left = text[start - 1 : start] if start else ""
    right = text[end:]
    if (
        candidate.group("model_at_end")
        and candidate.end() == len(norm(quote))
        and right.startswith(("\r", "\n"))
        and right.strip()
    ):
        # A wrap after the model can hide a suffix outside the proposed quote.
        return False
    if candidate.start() == 0 and quote[0].isalnum() and re.match(r"\w", left):
        return False
    return not (
        candidate.end() == len(norm(quote))
        and right
        and right[0] not in "\r\n,.;:!?()[]"
    )


def explicit_case_title(req: Check) -> Result | None:
    """Independently verify a single case title under an explicit store header."""
    if norm(req.accessory_type) not in {"case", "phone case"}:
        return None
    text = req.listing_text
    stores = list(re.finditer(r"(?im)^[ \t]*visit the store[ \t]*\r?$", text))
    if len(stores) != 1:
        return None
    body = text[stores[0].end() :]
    context = norm(body)
    if _AD_LABEL.search(body) or _TITLE_CONTEXT_RISK.search(context):
        return None
    if re.search(
        r"\b(?:variants?|options?|select(?:ed)?|choose|model selection)\b", context
    ):
        return None
    if re.search(r"(?im)^[ \t]*(?:fits?\b|compatible with\b|product type:)", body):
        return None

    # Require the accessory noun to delimit the complete model. Preserve the
    # original span and compare only after whitespace and case normalization.
    reverse = list(
        re.finditer(
            r"\bfor\s+([^,.;:!?]+?)\s+(?:phone\s+)?case(?=\s*(?:[,.;:!?]|$))",
            body,
            re.IGNORECASE,
        )
    )
    if len(reverse) != 1 or norm(reverse[0].group(1)) != norm(req.device_model):
        return None
    evidence = reverse[0].group()
    if unique_span(text, evidence) is None:
        return None

    # A repeated forward title is corroborating only if it repeats the model
    # literally or drops the manufacturer. Any other forward model is ambiguous.
    device = norm(req.device_model)
    short_device = device.split(" ", 1)[-1]
    for match in re.finditer(r"\bcase\s+for\s+([^,.;:!?\r\n]+)", body, re.IGNORECASE):
        repeated = re.sub(r"\s+\w+['’]s choice$", "", norm(match.group(1)))
        if repeated not in {device, short_device}:
            return None
    return Result(
        verdict="fits",
        reason="The item title names the exact requested device.",
        evidence=evidence,
    )


def decide(req: Check, facts: Facts) -> Result:
    lines = req.listing_text.splitlines()

    def grounded(quote: str | None) -> bool:
        return bool(quote and quote in lines and lines.count(quote) == 1)

    text = req.listing_text
    kind_span = unique_span(text, facts.kind_quote)
    if facts.uncertain or kind_span is None or not facts.kind.strip():
        return unknown()
    kind_line = norm(facts.kind_quote)
    kind = norm(facts.kind)
    kind_verified = grounded(facts.kind_quote) and (
        kind_line in {kind, "product type: " + kind}
        or kind_line.startswith(kind + " for ")
    )
    title_kind_verified = False
    prefix = ""
    if facts.variant_state == "selected":
        if not (
            facts.variant and facts.variant.strip() and grounded(facts.selection_quote)
        ):
            return unknown()
        selections = [
            line for line in lines if norm(line).startswith("selected variant:")
        ]
        if len(selections) != 1 or norm(
            facts.selection_quote or ""
        ) != "selected variant: " + norm(facts.variant):
            return unknown()
        prefix = norm(facts.variant) + " | "
    elif (
        facts.variant_state != "single"
        or facts.variant is not None
        or facts.selection_quote is not None
    ):
        return unknown()
    if not prefix and any(
        re.search(r"\b(variant|option|select(?:ed)?)s?\b", line, re.IGNORECASE)
        for line in lines
    ):
        return unknown()

    target = norm(req.device_model)
    supported, rejected, exclusive = [], [], set()
    markers = {
        "supports": ("fits ", "compatible with ", kind + " for "),
        "excludes": ("does not fit ", "not compatible with "),
        "only": ("fits only ", "only compatible with "),
    }
    applicable = set()
    positives = set()
    negatives = set()
    for claim in facts.claims:
        span = unique_span(text, claim.quote)
        device = norm(claim.device)
        if span is None or not device or advertising_context(text, span):
            return unknown()
        first, second = sorted((kind_span, span))
        if first[1] <= second[0] and _PRODUCT_BOUNDARY.search(
            text, first[1], second[0]
        ):
            return unknown()
        scope = norm(claim.variant) + " | " if claim.variant else ""
        traditional = grounded(claim.quote) and any(
            norm(claim.quote) == scope + marker + device
            for marker in markers[claim.relation]
        )
        if not traditional:
            if scope or prefix or claim.relation != "supports":
                return unknown()
            if not title_evidence(text, claim.quote, span, kind, device):
                return unknown()
            # The title must identify the same accessory used to classify the item.
            if not (kind_span[0] < span[1] and span[0] < kind_span[1]):
                return unknown()
            if not re.search(rf"(?<!\w){re.escape(kind)}(?!\w)", kind_line):
                return unknown()
            title_kind_verified = True
        elif claim.relation == "supports" and risky_title_context(text, span):
            return unknown()
        if scope != prefix:
            if not scope or not prefix:
                return unknown()
            continue
        applicable.add(norm(claim.quote))
        if claim.relation == "excludes":
            negatives.add(device)
        else:
            positives.add(device)
        if claim.relation == "only":
            exclusive.add(device)
        if device == target and claim.relation != "excludes":
            supported.append(claim.quote)
        elif (device == target and claim.relation == "excludes") or (
            device != target and claim.relation == "only"
        ):
            rejected.append(claim.quote)

    # Catch recognized statements omitted by the extractor.
    for line in map(norm, lines):
        if (
            any(
                line.startswith(prefix + marker)
                for group in markers.values()
                for marker in group
            )
            and line not in applicable
        ):
            return unknown()
    if (
        positives & negatives
        or (exclusive and len(positives) > 1)
        or (supported and rejected)
    ):
        return unknown()
    if not (kind_verified or title_kind_verified):
        return unknown()
    if facts.kind_relation == "different" and kind != norm(req.accessory_type):
        return Result(
            verdict="wrong_accessory",
            reason="The item is identified as a different accessory type.",
            evidence=facts.kind_quote,
        )
    if facts.kind_relation != "same":
        return unknown()
    if supported:
        return Result(
            verdict="fits",
            reason="The applicable statement names the exact requested device.",
            evidence=supported[0],
        )
    if rejected:
        return Result(
            verdict="does_not_fit",
            reason="The statement excludes this device or limits fit to a different device.",
            evidence=rejected[0],
        )
    return unknown()
