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
