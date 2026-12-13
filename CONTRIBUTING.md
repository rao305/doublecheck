# Contributing to DoubleCheck

Look for an [open good first issue](https://github.com/rao305/doublecheck/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
If you have a new case, open one issue with the expected outcome and a short
synthetic example. Add dependencies when a change needs another issue first.

## What you can contribute

- **Compatibility cases.** Add synthetic examples for model suffixes,
  selected variants, adjacent listings, and explicit exclusions.
- **Model names and aliases.** Start with examples that prove two names refer
  to the same exact variant. Include a similar nearby name that must still
  abstain. Keep broad marketing names and device catalogs out of the checker.
- **Missing wording.** Show the exact listing phrase we missed, such as an
  exclusion, alongside a weaker phrase that should produce no verdict.
- **Docs and translations.** Reproduce the steps, then propose the smallest
  correction or submit a complete translation with the language and the
  source document it matches. Link translations after review.

## Development setup

Use Python 3.11 or newer. From your fork or local checkout, run:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[dev]'
python -m pre_commit install
python -m pre_commit run --all-files
python -m mypy
python -m coverage run -m unittest discover -v
python -m coverage report
```

The hooks check Ruff lint, Ruff formatting, and Markdown syntax.
The tests run on synthetic input and need no provider keys. CI checks Python
3.11 and 3.14. The main ruleset also requires CodeQL and a squash pull request.

## Add a corpus case

1. Copy a nearby synthetic example from [the corpus](tests/corpus/) and give
   it a unique ID. Follow the fields in the [corpus guide](docs/CORPUS.md).
2. Replace listing and device details with invented data. Preserve the
   capitalization, punctuation, whitespace, and line breaks that matter.
3. Record the intended verdict. For claims with evidence, copy the exact
   quote from the synthetic input. Use null evidence for an abstention.
4. Run `python -m unittest tests.test_corpus -v` and review the changed fixture.
   If you changed evidence logic, include a sibling case that must still
   abstain.

## Open a pull request

- [ ] Use one issue and one branch. Choose a name such as
  `test/68-wrapped-model-spacing` or `docs/63-corpus-guide`.
- [ ] Use a Conventional Commit subject, such as
  `test: cover wrapped model spacing`.
- [ ] Link the issue and describe exactly what changed. Use `Closes #N` only
  when the acceptance criteria are complete.
- [ ] List the tests you ran and include any remaining verification.
- [ ] Check your diff for private screenshots, OCR, URLs and credentials.
- [ ] Resolve review conversations and let all required checks finish.

Review timing varies. Ask contribution questions in
[Discussions](https://github.com/rao305/doublecheck/discussions) or add a focused
question to the relevant issue. See the [code of conduct](CODE_OF_CONDUCT.md) and
[private security reporting guidance](SECURITY.md).
