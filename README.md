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
