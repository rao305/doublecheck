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
retrieval time, and any stated conditions. A fit requires confirmation of
the applicable manufacturer requirements.

Research adapters receive only the public listing URL. They resolve product
identity and provide explicitly scoped manufacturer compatibility sections.
Extraction proposes evidence and deterministic checks verify it. A source
adapter must separate instructions, other products, and general descriptions
from the actual manufacturer compatibility section before supplying it.
The SQLite cache stores only public research snapshots with a fixed expiry.
It excludes device inputs, decisions, and screenshots.

The fixture contract is exercised with `python -m unittest tests.test_links -v`.
The application returns an unavailable error until a research provider is
configured. Phone verification and a public release remain pending.

## Which URL should I share?

- Public listing: `https://shop.example/p/woven`. This canonical product
  URL passes the v2 URL validator. It identifies a product, not a purchase.
- Shared order: `https://shop.example/account/orders/example?view=receipt`.
  Do not submit this private receipt link; the query alone makes it invalid
  under the v2 validator.

Do not share checkout, account, or order pages, even when the URL has no
query string. The validator checks URL shape, not whether a page actually
requires sign-in. Copy the public product URL instead. Remove tracking
parameters from a public listing before sharing it: v2 rejects all shopper
URL queries, including tracking parameters. Never remove an order or
checkout link's query and treat the remaining path as a public listing.

## Ask a source-backed question

Clients can send `"guided": true` to opt in. DoubleCheck resolves the listing
variant first. It then asks for one fact at a time and returns the question
with a `missing_fact` object containing the fact's `kind`, its exact source
`quote`, and `source_url`. A component question can also name the component.

Keep the same `listing_url`, selected `variant_id`, and prior answers on
each request. For `needs_device`, send the exact `device_model` as before.
For `needs_fact`, add the matching field to the `answers` JSON object.

| Missing fact | Reply field | Meaning |
| --- | --- | --- |
| `component_model` | `answers.component_model` | Exact label on the relevant component |
| `part_code` | `answers.part_code` | Exact code on the existing part being replaced |
| `intended_use` | `answers.intended_use` | Intended use as stated by the manufacturer |
| `condition_met` | `answers.condition_met` | Boolean confirmation of all displayed requirements |

The current parser recognizes explicit manufacturer labels in the verified
conditions block. It accepts `Compatibility applies to: component model`,
optionally followed by a component name in parentheses, or `Compatibility
applies to: existing part code` and a labeled `Supported use:` row. For
existing part codes, only directional `Replaces` and `Does not replace` rows
are evidence. Once the identifier matches a source statement, the checker
requires confirmation of the manufacturer's scoped requirements, including
rows such as `Firmware 2.0 or later` that have no label. If several requirements
apply, the question quotes each one and the answer covers all of them. The
first exact quote and its source are also available in `missing_fact`.

Conflicting source scopes, unsatisfied requirements, and missing model or part
entries return `cannot_verify`. The absence of a match in a partial list
does not establish an exclusion. Unguided clients keep the existing states
and abstain if a source requires an unanswered fact.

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

```sh
python -m uvicorn link_app:app --host 127.0.0.1 --port 8001 --no-access-log --no-proxy-headers
```

The configured source uses a read-only HTTPS request to a validated public
address, with TLS checked for the manufacturer hostname. It rejects
redirects and changed product titles. It copies rendered evidence text and
applies only the selected compatibility group. Missing required condition
text causes the lookup to abstain with an unavailable response. No live AI
provider is needed for this source. The v1 service continues on its own port.

For the action order and expected phone smoke results, see the
[separate iPhone Shortcut guide](../shortcut/LINKS.md).

For the unregistered-link adapter contract and its live deployment gate, see
[Discovering links](DISCOVERY.md).

## Register one-way replacement evidence

Verify the manufacturer listing and its exact part number before enrolling a
replacement source. Set the variant `id` to the replacement part identifier,
`compatibility_heading` to the source section, and `requirements_heading` to
`null`. Put each applicable condition in its individual replacement claim.
Each entry in `replacements` contains these fields.

| Field | Meaning |
| --- | --- |
| `replacement_part` | Part sold by the selected variant |
| `existing_part` | Exact part that the shopper is replacing |
| `relation` | Explicit `supports` or `excludes` in the specified direction |
| `quote` | Verbatim source span that names both part codes |
| `condition` | Exact applicable qualifier from that span, or `null` for an unconditional claim |
| `row_sha256` | SHA-256 of the entire rendered paragraph or list item after the parser collapses ASCII whitespace |

The reader verifies one matching row in the registered section. Any change to
the reviewed row requires a fresh operator review. The checker asks for the
existing part code and any applicable qualifier. The reverse direction needs
its own source claim.

An operator-approved source URL may contain one numeric article selector if its
key matches the variant's `source_query_key`. The exact source is bound to the
registered manufacturer's domain and uses the usual DNS, TLS and redirect checks.
Shopper URLs and unregistered discovery retain the existing query restrictions.
The guided client may display a queried citation returned by the authenticated
API. This does not enable it to use that citation as a new listing URL.
