import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from fastapi import HTTPException

from checker import Result
from cli import main


class CliTests(unittest.TestCase):
    def run_cli(self, text: bytes):
        argv = [
            "doublecheck",
            "--device-model",
            "Nebula 73",
            "--accessory-type",
            "case",
        ]
        with (
            patch("sys.argv", argv),
            patch("sys.stdin", io.TextIOWrapper(io.BytesIO(text))),
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as errors,
        ):
            try:
                status = main()
            except SystemExit as exc:
                status = exc.code
            return status, output.getvalue(), errors.getvalue()

    def test_multiline_evidence_on_stdout(self):
        quote = "Fits Nebula\n73"
        expected = Result(verdict="fits", reason="Exact model match", evidence=quote)
        with patch("cli.evaluate", return_value=expected) as evaluate:
            status, out, err = self.run_cli(quote.encode())
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out), expected.model_dump())
        self.assertEqual(err, "")
        self.assertEqual(evaluate.call_args.args[0].listing_text, quote)

    def test_bad_input_and_unavailable_provider(self):
        for text in (b"", b"x" * 96001, b"\xff"):
            with self.subTest(size=len(text)):
                self.assertEqual(self.run_cli(text)[0], 2)
        with patch(
            "cli.evaluate",
            side_effect=HTTPException(503, "Model endpoint unavailable."),
        ):
            status, out, err = self.run_cli(b"Case for Nebula 73")
        self.assertEqual(
            (status, out, err.strip()), (3, "", "Model endpoint unavailable.")
        )
