# Link-first checker

The v2 ASGI application is separate from the v1 screenshot service. It exposes
`POST /v2/check` and requires the dedicated DoubleCheck bearer token even on
loopback. The request fields are `listing_url`, optional `variant_id`, and
optional `device_model`. The first slice accepts canonical HTTPS URLs without
queries, credentials, or fragments.

Send the listing first. For `needs_variant`, show the returned choices and send
the selected ID in the next request. For `needs_device`, ask for the full device
model and retain the selected ID. A `complete` result carries `fits`,
`does_not_fit`, or `cannot_verify`. Silence and conflicting sources produce
`cannot_verify`. An evidence record gives the primary-source URL, exact quote,
retrieval time, and any stated conditions. A fit with conditions is conditional
on those requirements.

Research adapters receive only the public listing URL. They resolve product
identity and provide explicitly scoped manufacturer compatibility sections.
Extraction proposes evidence and deterministic checks verify it. A source
adapter must separate instructions, other products, and general descriptions
from the actual manufacturer compatibility section before supplying it.
The SQLite cache stores only public research snapshots with a fixed expiry.
It excludes device inputs, decisions, and screenshots.

The fixture contract is exercised with `python -m unittest test_links -v`.
The application returns an unavailable error until a research provider is
configured. Phone verification and a public release remain pending.

## Configure an approved manufacturer source

Keep the manifest and SQLite path local. An operator registers exact public
listing and manufacturer-document URLs. A shared URL selects an existing
record. The device field never leaves the machine. The first route supports
manufacturer-direct listings identified by their URL and a checked document
title. Unsupported listings abstain.

Example manifest for a read-only Apple Support lookup:

```json
{
  "version": 1,
  "listings": [{
    "listing_url": "https://www.apple.com/shop/product/muwa3am/a/apple-pencil-usb-c",
    "manufacturer_domain": "apple.com",
    "variants": [{
      "id": "usb-c",
      "label": "Apple Pencil (USB-C)",
      "source_url": "https://support.apple.com/en-us/121318",
      "expected_title": "Apple Pencil (USB-C) - Tech Specs",
      "model_group": "iPad Models"
    }]
  }]
}
```

Set `DOUBLECHECK_SOURCE_MANIFEST` and `DOUBLECHECK_RESEARCH_CACHE` to
their local file paths. Supply `DOUBLECHECK_APP_TOKEN` to the process with
your existing hidden secret-entry workflow. The link server only needs the
app token for this route. Start it on its own loopback port:

    python -m uvicorn link_app:app --host 127.0.0.1 --port 8001 --no-access-log --no-proxy-headers

The configured source uses a read-only HTTPS request to a validated public
address, with TLS checked for the manufacturer hostname. It rejects
redirects and changed product titles. It copies rendered evidence text and
applies only the selected compatibility group. Missing required condition
text causes the lookup to abstain with an unavailable response. No live AI
provider is needed for this source. The v1 service continues on its own port.

For the phone test, use a separate duplicate and send the shared URL in
`listing_url`. If a result contains a variant or device question, submit the
selected `variant_id` or typed `device_model` with the same listing URL.
A complete response contains a verdict and any source evidence. Display
the quote, conditions, and source URL when present.

For the unregistered-link adapter contract and its live deployment gate, see
[Discovering links](DISCOVERY.md).
