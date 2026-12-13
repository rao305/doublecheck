"""Compare exact title rules and the DoubleCheck pipeline on synthetic OCR."""

import argparse
import asyncio
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from app import Adapter, evaluate, extract
from checker import Check, Facts, Result, Strict, explicit_case_title, unique_span

CORPUS = Path(__file__).parent / "tests" / "corpus"
MAX_CASES = 32
Mode = Literal["fixture", "live"]


class Expected(Strict):
    verdict: Literal["fits", "does_not_fit", "wrong_accessory", "cannot_verify"]
    evidence: str | None


class Case(Strict):
    id: str = Field(pattern=r"^[a-z0-9-]{1,64}$")
    source: Literal["synthetic"]
    scenario: list[str] = Field(min_length=1)
    request: Check
    facts: Facts
    expected: Expected


@dataclass(frozen=True)
class Observation:
    verdict: str | None
    evidence_span: tuple[int, int] | None
    exact_span: bool
    error_status: int | None = None


def load_cases() -> list[Case]:
    cases = [
        Case.model_validate(raw)
        for path in sorted(CORPUS.glob("*.json"))
        for raw in json.loads(path.read_text(encoding="utf-8"))
    ]
    if not cases or len({case.id for case in cases}) != len(cases):
        raise ValueError("Missing corpus or duplicate case IDs.")
    for case in cases:
        quote = case.expected.evidence
        if quote is None:
            if case.expected.verdict != "cannot_verify":
                raise ValueError("The expected verdict needs a quote.")
        elif (
            case.expected.verdict == "cannot_verify"
            or unique_span(case.request.listing_text, quote) is None
        ):
            raise ValueError("Expected evidence must be a unique verbatim source span.")
    return cases


def observe(case: Case, result: Result | None) -> Observation:
    verdict = result.verdict if result else "cannot_verify"
    quote = result.evidence if result else None
    span = unique_span(case.request.listing_text, quote)
    return Observation(verdict, span, quote == case.expected.evidence)


def summarize(rows: list[tuple[Case, Observation]]) -> dict[str, int]:
    return {
        "cases": len(rows),
        "expected_fits": sum(case.expected.verdict == "fits" for case, _ in rows),
        "correct_fits": sum(
            case.expected.verdict == outcome.verdict == "fits" for case, outcome in rows
        ),
        "exact_correct_fits": sum(
            case.expected.verdict == outcome.verdict == "fits" and outcome.exact_span
            for case, outcome in rows
        ),
        "false_fits": sum(
            outcome.verdict == "fits" and case.expected.verdict != "fits"
            for case, outcome in rows
        ),
        "abstentions": sum(outcome.verdict == "cannot_verify" for _, outcome in rows),
        "verdict_matches": sum(
            outcome.verdict == case.expected.verdict for case, outcome in rows
        ),
        "verdict_and_span_matches": sum(
            outcome.verdict == case.expected.verdict and outcome.exact_span
            for case, outcome in rows
        ),
        "provider_failures": sum(
            outcome.error_status is not None for _, outcome in rows
        ),
    }


async def run(
    mode: Mode, limit: int, live_adapter: Adapter = extract
) -> dict[str, object]:
    if mode not in {"fixture", "live"}:
        raise ValueError("Unknown benchmark mode.")
    if not 1 <= limit <= MAX_CASES:
        raise ValueError("Limit is out of range.")
    cases = load_cases()[:limit]
    rules = []
    pipeline = []
    details = []
    for case in cases:
        baseline = observe(case, explicit_case_title(case.request))

        async def fixture(_request: Check, facts: Facts = case.facts) -> Facts:
            return facts

        try:
            result = await evaluate(
                case.request, fixture if mode == "fixture" else live_adapter
            )
        except HTTPException as exc:
            outcome = Observation(None, None, False, exc.status_code)
        else:
            outcome = observe(case, result)
        rules.append((case, baseline))
        pipeline.append((case, outcome))
        expected_span = unique_span(case.request.listing_text, case.expected.evidence)
        details.append(
            {
                "id": case.id,
                "expected_verdict": case.expected.verdict,
                "expected_evidence_span": expected_span,
                "rules": asdict(baseline),
                "pipeline": asdict(outcome),
            }
        )
    return {
        "pipeline_mode": mode,
        "summary": {"rules": summarize(rules), "pipeline": summarize(pipeline)},
        "cases": details,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--fixture", action="store_true", help="Use offline fixture facts."
    )
    mode.add_argument(
        "--live", action="store_true", help="Call the configured provider."
    )
    parser.add_argument(
        "--limit", type=int, default=MAX_CASES, help=f"Case limit (1–{MAX_CASES})."
    )
    args = parser.parse_args()
    if not 1 <= args.limit <= MAX_CASES:
        parser.error(f"--limit must be between 1 and {MAX_CASES}.")
    try:
        report = asyncio.run(run("live" if args.live else "fixture", args.limit))
    except (OSError, ValueError, TypeError):
        parser.exit(2, "The built-in synthetic corpus failed validation.\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
