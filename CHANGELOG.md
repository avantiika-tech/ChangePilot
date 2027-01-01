# Changelog

All notable changes to ChangePilot are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project
aims to follow [Semantic Versioning](https://semver.org/) once it reaches a
first release.

## [Unreleased]

## [0.1.1] - 2027-01-01

- A call that already follows a change, such as one that now sends a new
  required parameter, is listed under "Looks already handled" instead of as
  breaking. `--fail-on affected` no longer fails because of it. Calls stay
  listed as breaking unless the code clearly shows that they are handled.

## [0.1.0] - 2027-01-01

First release.

### Added
- `changepilot` command line tool with `analyze` (readable or `--json`
  output, `--fail-on breaking|affected|never` exit codes for CI) and
  `review-patch` (safety-check a proposed fix without applying it).
  `python -m app` works too.
- `backend/pyproject.toml`, so `pip install .` installs the command.
- Agent skill in `skill/changepilot/SKILL.md`.
- CLI tests (`tests/test_cli.py`).
- "Not checked" warnings in the report for anything ChangePilot could not
  check or explain.
- URLs containing variables are now matched to API endpoints.
- Server base paths such as `/v1` are matched, a changed server address is
  reported, and calls to other hosts are marked.
- Look-alikes such as `dict.get("/x")` and `@app.get("/x")` are no longer
  counted as requests.
- Python files that start with a BOM are read, and unreadable files are listed.
- The report now leads with breaking changes that hit your code and counts
  each call once. `--all` shows every change in full.
- Adding a number format such as `int64` is no longer called breaking.
- Large specs load several times faster.
- Checked against two real upgrades: Adyen Checkout v69 to v71 and Twilio
  2.0.0 to 2.13.0.
- `$ref` definitions, nested objects, list items and `allOf` are now compared,
  and a request body that became required is reported.
  
### Changed
- Removed the duplicated patch-input validation in `analyze_migration`.

### Earlier in this release
- MIT `LICENSE`.
- Detailed `README.md` covering architecture, detected change types, usage,
  report format, safety model and limitations.
- `CONTRIBUTING.md` with setup, coding guidelines and pull request process.
- GitHub Actions workflow running the test suite on Python 3.10–3.13
  (Ubuntu) and Python 3.13 (Windows).
- `backend/requirements.txt`, `backend/requirements-dev.txt` and
  `backend/pytest.ini` so the tests run with a plain `pytest`.
- `ROADMAP.md` and this changelog.

## Development log

This is how ChangePilot was built before its first release, taken from the
commit history.

### 2026-10-19 — Deeper diffing, smarter impact analysis, patch actions
- Impact analysis resolves more real-world URLs: module-level constants,
  string concatenation, static f-strings, `requests.request("GET", ...)`
  and `params=` dictionaries; detects missing required query parameters
  (Shalini, `1e2a632`).
- URL-constant resolution and dynamic-URL edge cases fixed and tested
  (Shalini, `c9b62b9`).
- Migration plan entries carry a structured `patch_action`, such as
  `inspect_and_convert_value` or `manual_replacement_required`
  (Avantika, `20ec9cc`).
- Diff engine compares request-body and response properties, and detects
  format, enum, default and removed-status changes; endpoint matching rejects
  extra path segments and handles URL-encoded path parameters;
  recommendations quote the evidence for each change; dedicated test files
  for the analyzer, agent and pipeline (Shalini, `c764e60`).

### 2026-10-18 — Impact analysis, migration planning, safe patch pipeline
- First Python impact analyzer (AST-based HTTP call detection), path-level
  parameter merging and the first diff-engine tests (Shalini, `96be683`).
- Matching of API changes to affected calls (Shalini, `5ed99d9`).
- Migration planning and syntax-only patch verification (Avantika, `e912151`).
- Patch previews as unified diffs that are never applied (Avantika, `570519c`).
- Patch policy checks for file scope, empty patches, failed validation and
  auto-applied patches (Avantika, `ae4ec93`).
- `migration_pipeline` ties diffing, impact analysis, planning and patch
  review into one report (Avantika, `8a451ef`).

### 2026-10-17 — Project start
- Repository initialised with a basic OpenAPI diff engine (endpoint and
  parameter changes) and v1/v2 sample specs (Avantika, `ae325c6`).
