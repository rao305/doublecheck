# DoubleCheck

Check whether a shopping listing supports your exact device, with a verdict
and the source text that backs it up.

[![CI](https://github.com/rao305/doublecheck/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rao305/doublecheck/actions/workflows/ci.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-236447)](LICENSE)

![Synthetic Shortcut reproduction showing the verdict Fits and the evidence Fits Nebula 73 Pro](examples/shortcut-demo.svg)

*Reproduction of the screenshot Shortcut flow using a checked-in synthetic
test case. The pictured verdict and exact quote come from the offline suite.*

## Why DoubleCheck

A listing can mention several devices or versions of the same accessory.
DoubleCheck checks the full model and applicable variant, then quotes the
listing verbatim. When it cannot establish compatibility, it abstains.

## How it works

```mermaid
flowchart LR
    A[Screenshot] --> B[Extract text with Shortcuts]
    B --> C[Check exact device and accessory]
    C --> D[Verdict and exact quote]
```

The screenshot service uses a configurable extraction model and verifies its
output against the supplied text. The CLI accepts the same text on stdin.
The separate v2 link service checks evidence from manufacturer pages.

## Quick start

Use Python 3.11 or newer. This offline quick start exercises synthetic
listings. It needs no provider key.

```sh
git clone https://github.com/rao305/doublecheck.git
cd doublecheck
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python -m unittest tests.test_corpus -v
```

The corpus verifies exact quotes as well as abstentions. To run the screenshot
API with OpenRouter on your Mac, use `zsh run_openrouter.sh`. The launcher uses
loopback. Set up private HTTPS and an app token before connecting a phone.

## Install the iPhone Shortcut

Build a private duplicate using the [screenshot Shortcut guide](shortcut/SCREENSHOT.md).
The maintainer verified an exact-model fit and a near-model abstention on iPhone.
The guide walks through setup. A verified downloadable Shortcut export is
pending. The [separate link Shortcut guide](shortcut/LINKS.md) supports
the v2 test flow.

## Verdict examples

| Device | Synthetic listing excerpt | Verdict | Exact evidence |
| --- | --- | --- | --- |
| Nebula 73 Pro | Fits Nebula 73 Pro | `fits` | “Fits Nebula 73 Pro” |
| Nebula 73 | Does not fit Nebula 73 | `does_not_fit` | “Does not fit Nebula 73” |
| Lumen V8 | Fits Lumen V8 Ultra Max | `cannot_verify` | — |

The screenshot API can also return `wrong_accessory` when it has explicit proof
of a different product type. See the [API reference](docs/API.md) for fields,
limits, and HTTP responses.

## Contribute

Start with the [contributor guide](CONTRIBUTING.md) or
[good first issues](https://github.com/rao305/doublecheck/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
Synthetic corpus cases, exact wording improvements, and documentation make
good first contributions.

## Roadmap and scope

- **Screenshot checker:** The v1 Shortcut has been phone-tested. The public
  [release gate](https://github.com/rao305/doublecheck/issues/25) remains open.
- **Link checker:** Manufacturer-direct lookup is verified. Live discovery
  from an unregistered listing and the v2 iPhone run are still pending.
  See [discovery](https://github.com/rao305/doublecheck/issues/58) and the
  [phone test](https://github.com/rao305/doublecheck/issues/53).
- **Out of scope:** An accessory catalog, a browser extension, and
  compatibility claims without source evidence.

## License and credits

[MIT](LICENSE). Maintained by Rohit Rao.
