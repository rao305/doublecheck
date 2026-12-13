import json
import unittest
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from app import extract
from checker import Check


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_response_handling(self):
        req = Check(
            device_model="Nebula 73",
            accessory_type="case",
            listing_text="Case for Nebula 73",
        )
        client_type = httpx.AsyncClient
        facts = {
            "kind": "case",
            "kind_relation": "same",
            "kind_quote": req.listing_text,
            "variant_state": "single",
            "variant": None,
            "selection_quote": None,
            "uncertain": False,
            "claims": [],
        }
        valid = {"choices": [{"message": {"content": json.dumps(facts)}}]}
        pairs = (
            (httpx.Response(200, json=valid), False, True),
            (httpx.Response(200, content=b"x" * 256_001), False, False),
            (httpx.Response(200, content=b"malformed"), False, False),
            (httpx.Response(502), True, False),
        )
        for response, unavailable, usable in pairs:
            with self.subTest(status=response.status_code, size=len(response.content)):
                transport = httpx.MockTransport(
                    lambda request, response=response: response
                )
                with (
                    patch(
                        "app.httpx.AsyncClient",
                        side_effect=lambda transport=transport, **kw: client_type(
                            transport=transport, **kw
                        ),
                    ),
                    patch.dict(
                        "os.environ",
                        {
                            "DOUBLECHECK_BASE_URL": "http://fixture.invalid/v1",
                            "DOUBLECHECK_MODEL": "fixture",
                            "DOUBLECHECK_API_KEY": "",
                        },
                    ),
                ):
                    if unavailable:
                        with self.assertRaises(HTTPException) as exc:
                            await extract(req)
                        self.assertEqual(exc.exception.status_code, 503)
                    else:
                        result = await extract(req)
                        self.assertEqual(result is not None, usable)
