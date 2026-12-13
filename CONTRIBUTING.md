# Contributing

Use one issue, branch, and focused pull request per change. Include acceptance
criteria and dependencies in the issue. Use conventional commit subjects and
link the issue in the pull request. Review the diff and let the required checks
complete before merging.

Install the development dependencies with `python -m pip install '.[dev]'`.
Run `python -m ruff check .`, `python -m mypy`, and
`python -m coverage run -m unittest discover -v` followed by
`python -m coverage report`. Use synthetic fixtures and avoid real API calls
during tests.
