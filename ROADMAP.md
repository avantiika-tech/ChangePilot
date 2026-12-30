# ChangePilot Roadmap

This roadmap reflects the maintainers' current plans. Priorities may shift
based on feedback; suggestions are welcome as GitHub issues.

## Where we are (late 2026)

- [x] OpenAPI v1 → v2 diffing: endpoints, parameters, request bodies,
      responses (top-level, inline schemas)
- [x] Static Python impact analysis with URL, constant and f-string resolution
- [x] Evidence-based migration plan with structured patch actions
- [x] Safe patch review: preview, syntax check, policy check, never applied
- [x] 61 automated tests, CI on GitHub Actions
- [x] License, README, contribution guide

## Milestone 1 — Usable from the command line (v0.1)

Goal: someone can try ChangePilot on their own project in five minutes.

- [x] `changepilot analyze old.yaml new.yaml path/to/project` CLI with
      human-readable and `--json` output
- [x] Exit code that reflects breaking changes, so it can gate CI
- [x] Package as an installable project (`pyproject.toml`, `pip install .`)
- [ ] Publish to PyPI; rename the top-level package from `app` to
      `changepilot` first, so installing it cannot clash with a user's own
      `app` package
- [x] Code cleanup: remove the duplicated input validation in
      `analyze_migration`
- [x] Agent skill (`skill/changepilot/SKILL.md`) for Claude Code and
      similar tools
- [ ] Test coverage reporting in CI

## Milestone 2 — Deeper spec understanding (v0.2)

- [ ] Resolve `$ref` components in parameters, request bodies and responses
- [ ] Compare nested object properties and arrays, not just the top level
- [ ] Detect header and cookie parameter changes and authentication/security
      scheme changes
- [ ] Support JSON specs and OpenAPI 3.0 / Swagger 2.0 inputs
- [ ] Larger, realistic sample specs in `backend/samples/`

## Milestone 3 — Wider code coverage (v0.3)

- [ ] Recognise `httpx` / `aiohttp` client sessions with a `base_url`
- [ ] Follow URLs through simple helper functions and class attributes
- [ ] Report a confidence level for every affected call
- [ ] Explore JavaScript/TypeScript (`fetch`, `axios`) analysis

## Milestone 4 — Assisted migration and UI (v1.0)

- [ ] Optional LLM-generated fix proposals, passed through the existing
      verifier and policy pipeline (still never auto-applied)
- [ ] Web UI in `frontend/` to upload specs, browse the impact report and
      review patch diffs
- [ ] GitHub Action that comments the migration report on pull requests that
      change an OpenAPI file

## Not planned

- Automatically applying or committing code changes without human review.
- Executing the analyzed project's code.
