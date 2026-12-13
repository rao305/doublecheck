# Synthetic OCR corpus

The checked-in fixtures in `tests/corpus/` contain invented products,
device names and listing text. Keep screenshots, credentials, account
identifiers and copied private listings out of this corpus.

Each case has a unique `id`, a `source` of `synthetic`, `scenario` tags, the
three-field API `request`, and the fixture provider's structured `facts`.
The `expected` object records the verdict and literal quote, or null evidence
for an abstention. Preserve original whitespace in quotes and listing text.

Run `python -m unittest test_corpus -v` to check deterministic validation.
False fits are reported separately from abstentions and other mismatches.
These tests use fixture facts and make no paid calls. A separate provider
evaluation can compare live model judgments against the same expectations.
