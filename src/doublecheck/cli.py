"""Read OCR from stdin and print the same JSON verdict as POST /check."""

import argparse
import asyncio
import sys

from fastapi import HTTPException

from .app import BODY_LIMIT, evaluate
from .checker import Check


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device-model", required=True)
    parser.add_argument("--accessory-type", required=True)
    args = parser.parse_args()
    blob = sys.stdin.buffer.read(BODY_LIMIT + 1)
    if len(blob) > BODY_LIMIT:
        parser.error("Input exceeds the byte limit.")
    try:
        request = Check(
            device_model=args.device_model.strip(),
            accessory_type=args.accessory_type.strip(),
            listing_text=blob.decode("utf-8"),
        )
        if not request.listing_text.strip():
            raise ValueError("Listing text is empty.")
    except ValueError:
        parser.error(
            "Expected a device model, an accessory type, and UTF-8 listing text within the limits."
        )
    try:
        result = asyncio.run(evaluate(request))
    except HTTPException as exc:
        print(exc.detail, file=sys.stderr)
        return 3
    print(result.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
