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
