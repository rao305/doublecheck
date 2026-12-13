# Architecture

The CLI and the FastAPI route validate a bounded request, then share the same
evaluation function. The adapter sends listing text and the requested accessory
category to a configured model endpoint. The checker treats structured facts
as untrusted and verifies the verdict against verbatim evidence in the original
text. Normalization only affects comparisons. Ambiguity yields an abstention.

The loopback listener accepts local requests by default. Shortcut mode requires
a separate app token before accepting the body or calling the provider.
Successful verdict responses carry `Cache-Control: no-store`. The supplied
launcher disables access logging. A private HTTPS route is a separate boundary.
No app database, model catalog, or image upload is required.
