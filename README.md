# DoubleCheck

Check accessory compatibility from shopping-listing text and return a verdict
with a verbatim evidence quote. DoubleCheck abstains when the listing is unclear.

Install Python 3.11 or newer, create a virtual environment, and run
`python -m pip install -r requirements.txt`. Run offline tests with
`python -m unittest discover -v`.

For a local OpenRouter session, run `zsh run_openrouter.sh` from a checkout
whose virtual environment is named `.venv`. The launcher listens on Mac
loopback. Use `POST /check` with JSON containing `device_model`,
`accessory_type`, and `listing_text`.

Install the CLI with `python -m pip install .` and configure the same provider
environment variables as the API. Pass OCR on stdin.

```sh
printf '%s' 'Case for Nebula 73' | doublecheck --device-model 'Nebula 73' --accessory-type case
```

A verdict, including an abstention, exits 0. Invalid input exits 2 and an
unavailable provider exits 3.

## API contract

The full JSON schema is available at `/openapi.json`. `POST /check` accepts
three required nonblank text fields and rejects extra fields. The limits are
160 characters for `device_model`, 100 for `accessory_type`, 12,000 for
`listing_text`, and 96,000 bytes for the encoded request. The protected
Shortcut mode requires a dedicated bearer token.

A 200 response contains `verdict`, `reason`, and `evidence`. Verdicts are
`fits`, `does_not_fit`, `wrong_accessory`, or `cannot_verify`. Evidence
is an exact source quote or null. Responses with a verdict use
`Cache-Control: no-store`.

| HTTP status | Meaning |
| --- | --- |
| 401 | Missing or invalid app token |
| 413 | Request body exceeds 96,000 bytes |
| 422 | Invalid JSON fields or field length |
| 503 | Server authentication or model provider unavailable |

Errors contain one string field, `detail`. A 401 also includes
`WWW-Authenticate: Bearer`.
