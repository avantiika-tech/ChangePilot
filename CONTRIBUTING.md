# Contributing to ChangePilot

Thanks for your interest in improving ChangePilot! This guide explains how to
set up the project, what we expect from a change, and how reviews work.

## Ground rules

- Be respectful and constructive in issues, reviews and discussions.
- Keep ChangePilot's [safety model](README.md#safety-model) intact: code is
  analyzed statically, patches are never applied or executed automatically,
  and results never claim more certainty than the evidence supports.
- Discuss large changes in an issue before writing a lot of code.

## Ways to contribute

- **Report a bug** — open an issue with the two OpenAPI snippets and the
  Python call that reproduce it, plus the output you expected.
- **Suggest a feature** — check the [roadmap](ROADMAP.md) first, then open
  an issue describing the use case.
- **Improve detection** — new change types, better URL resolution, more HTTP
  client libraries.
- **Improve docs and examples** — clearer explanations and more sample specs
  are always welcome.

Issues labelled `good first issue` are a good place to start.

## Development setup

```bash
git clone https://github.com/<your-username>/ChangePilot.git
cd ChangePilot/backend
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pytest
```

Python 3.10 or newer is required (the code uses `X | None` type hints).

## Making a change

1. Create a branch from `main` with a descriptive name:
   `feat/ref-schema-support`, `fix/fstring-url-resolution`, `docs/readme-usage`.
2. Make focused commits. Write messages in the imperative mood, e.g.
   `Add enum change detection for request bodies`.
3. **Add or update tests.** Every new change type, detection rule or bug fix
   needs a test in `backend/tests/` that would fail without your change.
4. Run the full suite locally with `pytest` before pushing.
5. Update `README.md`, `CHANGELOG.md` (under *Unreleased*) and, if relevant,
   `ROADMAP.md`.

## Coding guidelines

- Follow PEP 8 and keep functions small and well named.
- Add type hints to new public functions and a short docstring explaining
  *what* they return.
- New API changes must go through `add_change()` in `diff_engine.py` so every
  change has the same shape: `type`, `severity`, `breaking`, `method`,
  `path`, `message`, `evidence`.
- New change types should have matching guidance in `MIGRATION_GUIDANCE` and
  a `PATCH_ACTIONS` entry in `migration_agent.py`.
- Never `import`, `exec` or `eval` user code. Use `ast`.
- Prefer a conservative result (`manual_review_required`) over a guess.

## Pull requests

- Fill in the pull request description: what changed, why, and how you
  tested it.
- Keep each pull request to one logical change.
- GitHub Actions runs the test suite on every push and pull request; it must
  be green before merging.
- Maintainers may push directly to `main` after running the full test suite.
  Pull requests from other contributors need one maintainer review.

## Reporting security issues

If you find a way to make ChangePilot execute or modify analyzed code, please
do not open a public issue. Contact the maintainers privately through
GitHub first.

## License

By contributing, you agree that your contributions will be licensed under the
[MIT License](LICENSE).
