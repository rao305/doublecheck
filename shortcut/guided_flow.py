"""Offline reference client for the native guided Shortcuts action recipe."""

import json
from collections.abc import Callable, Sequence

from doublecheck.link_check import (
    LinkRequest,
    LinkResult,
    MissingFact,
    evidence_url,
    public_url,
)

MAX_REQUESTS = 6
CHECK_FAILED = "Check failed. DoubleCheck did not return a usable result."
CANNOT_VERIFY = "Cannot verify compatibility."
VERDICTS = {
    "fits": "Fits",
    "does_not_fit": "Does not fit",
    "cannot_verify": "Cannot verify",
}

Post = Callable[[dict[str, object]], tuple[int, object]]
Choose = Callable[[str, dict[str, str]], str | None]
Ask = Callable[[str, MissingFact], str | bool | None]


def final_result(result: LinkResult) -> str:
    if result.verdict not in VERDICTS:
        return CHECK_FAILED
    lines = [VERDICTS[result.verdict]]
    if result.reason:
        lines.append(result.reason)
    if result.verdict != "cannot_verify":
        evidence = result.evidence
        if not evidence or not evidence.quote.strip():
            return CHECK_FAILED
        if evidence_url(evidence.source_url) != evidence.source_url:
            return CHECK_FAILED
        if evidence.conditions:
            lines[0] += " under the stated conditions"
        lines.extend((f"“{evidence.quote}”", evidence.source_url))
        lines.extend(evidence.conditions)
    return "\n".join(lines)


def run_guided(shared_urls: Sequence[str], post: Post, choose: Choose, ask: Ask) -> str:
    if len(shared_urls) != 1:
        return "Share one public HTTPS product URL."
    url = shared_urls[0]
    try:
        if url != public_url(url):
            return "Share one public HTTPS product URL."
        LinkRequest(listing_url=url)
    except ValueError:
        return "Share one public HTTPS product URL."

    answers: dict[str, str | bool] = {}
    request: dict[str, object] = {"listing_url": url, "guided": True}
    for attempt in range(MAX_REQUESTS):
        try:
            status, payload = post({**request, "answers": dict(answers)})
            if status != 200:
                return f"Check failed (HTTP {status})."
            result = LinkResult.model_validate_json(json.dumps(payload))
            selected = request.get("variant_id")
            if result.product and selected and selected != result.product.id:
                return CHECK_FAILED
            if result.state == "complete":
                return final_result(result)
            if attempt + 1 == MAX_REQUESTS:
                return "Cannot verify compatibility within six requests."
            if result.state == "needs_variant":
                choices = {f"{row.label} ({row.id})": row.id for row in result.choices}
                ids = set(choices.values())
                if (
                    selected
                    or not ids
                    or len(ids) != len(result.choices)
                    or not result.question
                ):
                    return CHECK_FAILED
                selected = choose(result.question, choices)
                if selected is None:
                    return CANNOT_VERIFY
                if selected not in ids:
                    return CHECK_FAILED
                request["variant_id"] = selected
                continue

            fact = result.missing_fact
            if (
                not result.product
                or not fact
                or not result.question
                or not fact.quote.strip()
                or evidence_url(fact.source_url) != fact.source_url
                or (result.state == "needs_device") != (fact.kind == "device_model")
                or fact.kind in answers
                or fact.kind in request
            ):
                return CHECK_FAILED
            request["variant_id"] = result.product.id
            answer = ask(result.question, fact)
            if fact.kind == "condition_met":
                if answer is not True:
                    return CANNOT_VERIFY
            elif (
                not isinstance(answer, str)
                or not answer.strip()
                or answer.strip().casefold() in {"unknown", "not sure", "i don't know"}
            ):
                return CANNOT_VERIFY
            if fact.kind == "device_model":
                request[fact.kind] = answer
            else:
                assert isinstance(answer, (str, bool))
                answers[fact.kind] = answer
        except (OSError, TypeError, ValueError):
            return CHECK_FAILED
    return CHECK_FAILED
