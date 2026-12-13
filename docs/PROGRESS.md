# Progress

- The README bootstrap established main, and the checker baseline merged via PR #26 after both CI jobs passed.
- The four milestones and 25 issues are tracked in GitHub. Issues remain open until their
  changes can be reviewed and merged.
- The Mac implementation includes bearer token authentication for the Shortcut
  contract and a loopback-only launcher. Live phone verification is pending an
  owner-approved private HTTPS route.
- Hosted lint, types, tests, coverage, and CodeQL pass on main. The active main
  ruleset requires both Python CI jobs and CodeQL. The dependency graph API
  still returns 404, so dependency review remains unverified. The public release
  remains pending.

## Local verification

- 29 unit and contract tests passed on Python 3.14. Ruff and mypy passed,
  and line coverage was 93%.
- A clean wheel install served an authenticated loopback request with exact
  evidence, rejected an unauthenticated request before inference, and abstained
  for a near match. The installed CLI returned an identical verdict.
- The smoke provider used only local synthetic text. The smoke did not spend
  provider credits or reach the iPhone.

## Owner dependencies

- [Provide or approve a private HTTPS path from the iPhone](https://github.com/rao305/doublecheck/issues/11).
- GitHub Projects access needs additional authorization. The issues and
  milestones remain available without a separate project board.

## Link-first v2

- The owner reported the v1 iPhone test returned a fit for the exact Pro model
  and an abstention for the base model. The existing Shortcut and server are
  kept separate from v2.
- The v2 fixture contract, public-source lookup and link-first phone test are
  tracked in #51, #52 and #53. A v2 release depends on the phone test.

- The separate v2 endpoint passed an authenticated loopback check for a public
  manufacturer source. It returned exact evidence and a stated condition, and
  abstained for the unlisted near match using the public research cache.

- Unregistered link discovery now has a bounded provider contract and offline
  HTTP verification for two held-out product types. The optional Tavily free-plan adapter passes mocked discovery and proof
  checks. A real lookup with an owner-supplied free developer key remains
  open under #58. The manufacturer-direct route remains verified, and #53
  tracks the separate v2 iPhone test.

## Contributor readiness

- The public README includes a synthetic demonstration and an offline quick
  start. The contributor guide covers corpus cases and the required checks.
- Repository topics and the [welcome Discussion](https://github.com/rao305/doublecheck/discussions/78)
  are live. Starter tasks are listed under
  [good first issue](https://github.com/rao305/doublecheck/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
- GitHub detects the MIT license. The code of conduct points to the maintainer
  for private reports. GitHub private vulnerability reporting is currently
  off, so use the private maintainer route in the [security policy](../SECURITY.md).
