# Synthetic OCR corpus

The checked-in fixtures in `tests/corpus/` contain invented products,
device names and listing text. Keep screenshots, credentials, account
identifiers and copied private listings out of this corpus.

Keep one JSON object per numbered file. Give new cases the next numeric
prefix so existing benchmark order stays stable. Each case has a unique `id`, a `source` of `synthetic`, `scenario` tags, the
three-field API `request`, and the fixture provider's structured `facts`.
The `expected` object records the verdict and literal quote, or null evidence
for an abstention. Preserve original whitespace in quotes and listing text.

Run `python -m unittest tests.test_corpus -v` to check deterministic validation.
False fits are reported separately from abstentions and other mismatches.
These tests use fixture facts and make no paid calls. A separate provider
evaluation can compare live model judgments against the same expectations.

## Recreate a private listing safely

Use the listing only to understand the shape of the evidence. Do not copy the
original screenshot or OCR into an issue, fixture, commit, or pull request.

- Invent product, device, variant, seller and listing identifiers. Omit prices,
  account/order details, personal data, tracking links and credentials.
- Recreate only the relevant text layout: keep heading relationships, ordering,
  line breaks, indentation, spacing, punctuation and capitalization.
- Preserve exclusions, negation, model suffixes and selected-variant markers.
  Do not turn a nearby device mention into a compatibility assertion.
- Check that the expected evidence is an exact substring of the final synthetic
  `request.listing_text`, including whitespace. If the recreated text cannot
  prove a verdict, expect an abstention and use null evidence instead.

For example, both snippets below are invented. The first stands in for an
observed layout, not actual private OCR:

```text
Product type: Case
Does not fit Sample Q4 Max
Fits Sample Q4
```

A fixture can use that same layout with different invented names:

```text
Product type: Case
Does not fit Comet Z9 Max
Fits Comet Z9
```

With `device_model` set to `Comet Z9 Max`, the expected verdict is
`does_not_fit` and the evidence is exactly `Does not fit Comet Z9 Max`.
Do not shorten the exclusion to `Comet Z9` or use the adjacent positive quote.
Run the corpus test after preparing a fixture to check the intended result and
literal evidence.

## Compare rules with the provider pipeline

From the repository root, run the offline fixture benchmark:

```sh
python benchmark.py --fixture --limit 32
```

To test the live model later, configure the provider environment for DoubleCheck
and explicitly opt in. The command makes at most one provider request per case.

```sh
python benchmark.py --live --limit 32
```

Both arms receive the same checked-in synthetic OCR in stable file order. The
rules arm uses the existing title-scoped case rule and abstains outside its
scope. The pipeline arm uses the same evaluation as the API, including its
evidence checks and title fallback. Fixture mode supplies canned extraction
facts and measures pipeline behavior with those facts.

The JSON report includes the expected verdict and evidence span for each case.
Spans use zero-based character offsets with an exclusive end in the unchanged
OCR. Correct-fit coverage is correct fits divided by expected fits. The
exact-correct-fit count also requires the expected span. False fits count
predicted fits on cases that expect another verdict. Abstentions and provider
errors have separate counts. Provider error messages and credentials are
excluded from the report.

### Read an offline result

Run `python benchmark.py --fixture --limit 20` from the repository root.
Check that `pipeline_mode` is `fixture`. For cases 001 through 020, five
expected a fit and the other fifteen expected a different verdict.

| Arm | False fits among the 15 other cases | Correct-fit coverage |
| --- | ---: | ---: |
| Rules | 0/15 (0%) | 1/5 (20%) |
| Pipeline with fixture facts | 0/15 (0%) | 5/5 (100%) |

Both arms avoided recommending an incompatible or unverified match in
these cases. The rules arm also abstained on four of the five expected
fits. Checking coverage alongside false fits makes those misses visible.
These counts describe the synthetic cases with supplied facts. They do
not measure a live provider's extraction accuracy.
