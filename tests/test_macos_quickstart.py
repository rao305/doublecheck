"""Offline checks for credential isolation and scoped stop."""

import json
import os
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from macos import quickstart


class QuickStartTests(unittest.TestCase):
    def test_runtime_input_requires_distinct_correct_credential(self):
        app_token = "fixture_" + "a" * 32
        provider = "tvly-fixture-only"
        data = {"app_token": app_token, "provider_key": provider}
        self.assertEqual(
            quickstart.valid_runtime_inputs("v2", json.dumps(data).encode()),
            (app_token, provider),
        )
        for mode, invalid in (
            ("v1", data),
            ("v2", {**data, "provider_key": provider + "\n"}),
            ("v2", {**data, "extra": "extra"}),
            ("v2", {**data, "app_token": "too_short"}),
        ):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                quickstart.valid_runtime_inputs(mode, json.dumps(invalid).encode())

    def test_unsafe_runtime_directory_is_rejected(self):
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            unsafe = base / "unsafe"
            unsafe.mkdir()
            unsafe.chmod(0o755)
            alias = base / "alias"
            alias.symlink_to(unsafe, target_is_directory=True)
            for path in (unsafe, alias):
                with self.subTest(path=path.name), self.assertRaises(PermissionError):
                    quickstart.private_directory(path)
            good = base / "good"
            quickstart.private_directory(good)
            self.assertEqual(good.stat().st_mode & 0o777, 0o700)

    def test_control_never_connects_to_a_regular_file(self):
        with (
            TemporaryDirectory() as temporary,
            patch.object(quickstart, "RUN", Path(temporary)),
        ):
            quickstart.socket_path(quickstart.SERVICES[0]).write_bytes(b"")
            with patch.object(quickstart.socket, "socket") as connection:
                self.assertIsNone(quickstart.control(quickstart.SERVICES[0]))
            connection.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "requires a POSIX socket")
    def test_stop_leaves_unmanaged_listener_running(self):
        with (
            TemporaryDirectory() as temporary,
            patch.object(quickstart, "RUN", Path(temporary)),
            quickstart.socket.socket() as listener,
        ):
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            service = replace(quickstart.SERVICES[0], port=listener.getsockname()[1])
            with patch("builtins.print"):
                self.assertFalse(quickstart.stop(service))
            self.assertTrue(quickstart.port_open(service))

    def test_v2_commands_only_target_v2(self):
        with (
            TemporaryDirectory() as temporary,
            patch.object(quickstart, "RUN", Path(temporary)),
            patch.object(quickstart, "stop", return_value=True) as stop,
            patch.object(quickstart, "start", return_value=True) as start,
            patch.object(quickstart, "smoke_v2", return_value=True) as smoke,
        ):
            self.assertEqual(quickstart.main(["restart-v2"]), 0)
            self.assertEqual(quickstart.main(["smoke-v2"]), 0)
            stop.assert_called_once_with(quickstart.SERVICES[1])
            start.assert_called_once_with(quickstart.SERVICES[1])
            smoke.assert_called_once_with(quickstart.SERVICES[1])

    def test_v2_restart_refuses_to_start_after_failed_stop(self):
        with (
            patch.object(quickstart, "stop", return_value=False),
            patch.object(quickstart, "start") as start,
        ):
            self.assertFalse(quickstart.restart_v2(quickstart.SERVICES[1]))
            start.assert_not_called()

    def test_pilot_requires_one_search_and_skips_cached_data(self):
        from unittest.mock import Mock

        token = "fictional_" + "a" * 32
        with (
            patch.dict(
                os.environ,
                {
                    "DOUBLECHECK_TAVILY_POLICY": "/test/policy.json",
                    "DOUBLECHECK_RESEARCH_CACHE": "/test/cache.sqlite",
                    "DOUBLECHECK_SOURCE_MANIFEST": "",
                },
            ),
            patch("tavily_discovery.read_policy") as policy,
            patch("link_app.configured_service") as configured,
            patch.object(quickstart.http.client, "HTTPConnection") as connection,
        ):
            policy.return_value.max_searches = 2
            self.assertEqual(
                quickstart.pilot_check(quickstart.SERVICES[1], token), b"configuration"
            )
            policy.return_value.max_searches = 1
            configured.return_value.cache.get.return_value = Mock()
            self.assertEqual(
                quickstart.pilot_check(quickstart.SERVICES[1], token), b"cached"
            )
            connection.assert_not_called()

    def test_fixed_loopback_pilot_returns_only_verified_evidence(self):
        from unittest.mock import Mock

        token = "fictional_" + "a" * 32
        with (
            patch.dict(
                os.environ,
                {
                    "DOUBLECHECK_TAVILY_POLICY": "/test/policy.json",
                    "DOUBLECHECK_RESEARCH_CACHE": "/test/cache.sqlite",
                    "DOUBLECHECK_SOURCE_MANIFEST": "",
                },
            ),
            patch("tavily_discovery.read_policy", return_value=Mock(max_searches=1)),
            patch("link_app.configured_service", return_value=Mock(cache=None)),
            patch.object(quickstart.http.client, "HTTPConnection") as connection,
        ):
            local = connection.return_value
            response = local.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(
                {
                    "verdict": "fits",
                    "evidence": {
                        "source_url": quickstart.PILOT_SOURCE,
                        "quote": quickstart.PILOT_MODEL,
                    },
                }
            ).encode()
            self.assertEqual(
                quickstart.pilot_check(quickstart.SERVICES[1], token), b"200 fits"
            )
            connection.assert_called_once_with("127.0.0.1", 8001, timeout=10)
            method, path, body, headers = local.request.call_args.args
            self.assertEqual((method, path), ("POST", "/v2/check"))
            self.assertEqual(
                json.loads(body),
                {
                    "listing_url": quickstart.PILOT_LISTING,
                    "device_model": quickstart.PILOT_MODEL,
                },
            )
            self.assertEqual(headers["Authorization"], "Bearer " + token)
            response.read.return_value = (
                b'{"verdict":"fits","evidence":{"quote":"other"}}'
            )
            self.assertEqual(
                quickstart.pilot_check(quickstart.SERVICES[1], token), b"200 unexpected"
            )

    def test_usage_output_recognizes_only_fixed_categories(self):
        target = quickstart.SERVICES[1]
        with (
            patch.object(
                quickstart, "control_reply", return_value=b"tavily_free_eligible"
            ) as command,
            patch("builtins.print") as output,
        ):
            self.assertTrue(quickstart.usage_v2(target))
            command.assert_called_once_with(target, b"usage-v2\n", timeout=6)
            output.assert_called_once_with(
                "v2 usage: the API key is accepted and free credits are available"
            )
        with (
            patch.object(
                quickstart, "control_reply", return_value=b"private upstream detail"
            ),
            patch("builtins.print") as output,
        ):
            self.assertFalse(quickstart.usage_v2(target))
            output.assert_called_once_with(
                "v2 usage: an updated managed v2 worker is required"
            )
