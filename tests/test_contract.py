"""Contract regressions for clients consuming the OpenAPI description."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import app


class ContractTests(unittest.TestCase):
    def test_documented_limits_and_error_responses(self):
        spec = app.openapi()
        operation = spec["paths"]["/check"]["post"]
        shape = operation["requestBody"]["content"]["application/json"]["schema"]
        self.assertFalse(shape["additionalProperties"])
        self.assertEqual(
            set(shape["required"]), {"device_model", "accessory_type", "listing_text"}
        )
        for name, maximum in {
            "device_model": 160,
            "accessory_type": 100,
            "listing_text": 12000,
        }.items():
            self.assertEqual(shape["properties"][name]["maxLength"], maximum)

        token = "fixture-" + "x" * 40
        headers = {"Authorization": "Bearer " + token}
        with (
            patch.dict(
                "os.environ",
                {
                    "DOUBLECHECK_APP_TOKEN": token,
                    "DOUBLECHECK_REQUIRE_TOKEN": "1",
                    "DOUBLECHECK_API_KEY": "",
                    "DOUBLECHECK_BASE_URL": "",
                    "DOUBLECHECK_MODEL": "",
                },
            ),
            TestClient(app, client=("127.0.0.1", 52000)) as client,
        ):
            responses = [
                client.post("/check", content=b"{}"),
                client.post("/check", content=b"x" * 96001, headers=headers),
                client.post("/check", content=b"{}", headers=headers),
                client.post(
                    "/check",
                    json={
                        "device_model": "Nova 21",
                        "accessory_type": "case",
                        "listing_text": "Case",
                    },
                    headers=headers,
                ),
            ]
        self.assertEqual(
            [response.status_code for response in responses], [401, 413, 422, 503]
        )
        self.assertEqual(responses[0].headers["WWW-Authenticate"], "Bearer")
        for response in responses:
            schema = operation["responses"][str(response.status_code)]["content"][
                "application/json"
            ]["schema"]
            component = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
            self.assertEqual(set(response.json()), set(component["required"]))
            self.assertIsInstance(response.json()["detail"], str)
