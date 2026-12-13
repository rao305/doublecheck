# Discovering links without listing registrations

`DiscoveryResearch` accepts a provider that receives only the canonical public
listing URL. It passes a deadline and byte cap and verifies the returned
observations before they can enter the public cache or compatibility checker.
It can use the existing direct-source adapter as a fast path for registered
manufacturer links.

Each listing variant supplies a span over rendered identity text. The span
must name the product or variant, identify the manufacturer, and carry exactly
one explicit manufacturer part number. Any uncovered or overlapping product
identity makes the listing unresolved. A candidate support document needs its
own manufacturer and exact part-number evidence and a URL on a separately
approved manufacturer domain. Seller SKUs, title similarity, and a domain
substring are insufficient. All resolved variants are preserved, even when
one has no manufacturer evidence. Device input stays with DoubleCheck.

The adapter receives no device profile, Shortcut token, provider key, or
private screenshot. A live adapter must independently enforce public network
destinations and return actual source observations. Its output is read as
data and cannot choose a fetch destination inside DoubleCheck. The verifier
does not establish that a fabricated body came from a website. A live
adapter must provide that provenance itself. The built-in manifest still
works for its registered manufacturer-direct listing.

A deployment can construct a `LinkService` with `DiscoveryResearch`, a
`LineExtractor`, and the existing `ResearchCache`, then pass it to
`create_link_app`. The default server does not silently enable a fixture or
a network discovery service. To discover new live listings, select a
supported public listing and search provider and approve its credentials or
budget only if it requires them. Unregistered live listings currently abstain.
The separate v2 iPhone test remains a release gate.
