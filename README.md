# ChangePilot

[![Tests](https://github.com/avantiika-tech/ChangePilot/actions/workflows/tests.yml/badge.svg)](https://github.com/avantiika-tech/ChangePilot/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

**ChangePilot helps you survive API upgrades.** Give it two versions of an
OpenAPI specification and a Python codebase, and it tells you:

1. **What changed** in the API — removed endpoints, new required parameters,
   type changes, request/response body changes, and more.
2. **Which lines of your code are affected** — by statically finding HTTP
   calls (`requests.get(...)`, `client.request("POST", ...)`, …) and matching
   them to the changed endpoints.
3. **What to do about it** — an evidence-based migration plan with a
   suggested action for every change.
4. **Whether a proposed fix is safe to review** — a patch preview that is
   syntax-checked and policy-checked, but **never applied or executed**.

> ChangePilot is an early-stage project. It is conservative by design: it
> reports evidence and recommendations, and it never rewrites your code on
> its own.

---

## Table of contents

- [How it works](#how-it-works)
- [What it detects](#what-it-detects)
- [Getting started](#getting-started)
- [Usage](#usage)
- [Report format](#report-format)
- [Project layout](#project-layout)
- [Safety model](#safety-model)
- [Limitations](#limitations)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)

## How it works

```
 old spec (v1.yaml) ─┐
                     ├─► diff_engine ──► API changes ─┐
 new spec (v2.yaml) ─┘                                ├─► impact_analyzer.match ─► migration_agent ─► migration plan
                                                      │
 your Python code ────► impact_analyzer (AST) ─► HTTP calls ┘

 proposed fix ─► patch_generator ─► patch_verifier ─► patch_policy ─► "ready for review" (never applied)
```

| Module | Responsibility |
| --- | --- |
| `app/diff_engine.py` | Loads OpenAPI YAML and compares two versions operation by operation. |
| `app/impact_analyzer.py` | Parses Python files with `ast` (no code is executed) to find HTTP calls, resolves static URLs, constants, f-strings and `params=` dicts, and matches them to API changes. |
| `app/url_resolver.py` | Works out request URLs, including ones that contain variables. |
| `app/servers.py` | Reads server addresses, so a base path such as `/v1` is matched. |
| `app/schema_resolver.py` | Follows `$ref` and flattens nested schemas into names like `address.city` and `tags[]`. |
| `app/unchecked.py` | Lists everything ChangePilot could not check. |
| `app/migration_agent.py` | Turns matched changes into a migration plan with guidance and a structured `patch_action`. |
| `app/patch_generator.py` | Builds a unified diff preview of a proposed change. |
| `app/patch_verifier.py` | Checks that proposed Python code is syntactically valid, without running it. |
| `app/patch_policy.py` | Blocks patches that touch the wrong file, have no changes, fail validation, or claim to have been applied. |
| `app/migration_pipeline.py` | Public entry points that tie everything together. |
| `app/cli.py` | The `changepilot` command: `analyze` and `review-patch`. |

## What it detects

| Change type | Breaking? |
| --- | --- |
| `removed_endpoint` | yes |
| `added_endpoint` | no |
| `removed_parameter` / `added_parameter` | depends on requiredness |
| `parameter_became_required` | yes |
| `parameter_type_changed` | yes |
| `parameter_format_changed` | depends |
| `parameter_enum_changed` | depends |
| `parameter_default_changed` | no |
| `request_body_property_added` / `_removed` / `_type_changed` / `_became_required` | depends |
| `response_property_added` / `_removed` / `_type_changed` | depends |
| `response_status_removed` | yes |

Path-level and operation-level parameters are merged, so a parameter moved
between the two levels is not reported as a false change.

## Getting started

Requirements: **Python 3.10 or newer**.

```bash
git clone https://github.com/avantiika-tech/ChangePilot.git
cd ChangePilot/backend

python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate

pip install -r requirements.txt -r requirements-dev.txt
pytest
```

## Usage

### Command line

Install the `changepilot` command from the `backend/` directory:

```bash
pip install .
# or, isolated from your other projects:
pipx install "git+https://github.com/avantiika-tech/ChangePilot.git@v0.1.0#subdirectory=backend"
```

```bash
changepilot analyze old.yaml new.yaml path/to/project          # readable report
changepilot analyze old.yaml new.yaml path/to/project --json   # full JSON report
changepilot analyze old.yaml new.yaml path/to/project --all    # every change in full
changepilot review-patch client.py client_fixed.py             # check a proposed fix
```

Without installing, `python -m app ...` from `backend/` does the same.

Exit codes make `analyze` usable as a CI gate:

| Code | Meaning |
| --- | --- |
| `0` | Nothing found at the chosen `--fail-on` level |
| `1` | Breaking changes found (`--fail-on breaking`, the default), or breaking changes that hit your code (`--fail-on affected`) |
| `2` | Invalid input: missing file, unreadable spec, bad arguments |

`--fail-on never` always exits `0`. For `review-patch`, `0` means the patch
is ready for review and `1` means it was blocked.

### Use it from an AI agent

[`skill/changepilot/SKILL.md`](skill/changepilot/SKILL.md) is an agent skill
for Claude Code and similar tools. It tells the agent when to run
ChangePilot, how to read the report, and to check every proposed fix with
`review-patch` before asking you to apply it.

### Python API

Run from the `backend/` directory.

#### Analyze an API upgrade

```python
from app.migration_pipeline import analyze_migration

report = analyze_migration(
    old_spec_path="samples/v1.yaml",
    new_spec_path="samples/v2.yaml",
    project_path=".",            # the Python project to scan
)

print(report["summary"])
for step in report["migration_plan"]:
    print(step["change_type"], step["method"], step["path"], "->", step["patch_action"])
```

With the bundled samples, ChangePilot notices that `GET /users/{id}` changed
its `id` parameter from `integer` to `string` and gained a required `include`
query parameter, and it points at line 4 of `sample_client.py`:

```
added_parameter GET /users/{id} -> inspect_parameter_requirements
parameter_type_changed GET /users/{id} -> inspect_and_convert_value
```

#### Review a proposed fix

```python
from app.migration_pipeline import review_migration_patch

result = review_migration_patch(
    original_code=open("sample_client.py").read(),
    proposed_code=fixed_source,           # e.g. written by you or an LLM
    filename="sample_client.py",
)

print(result["ready_for_review"])         # True / False
print(result["policy"]["errors"])         # why it was blocked, if it was
print(result["preview"]["patch"])         # unified diff
```

You can also pass `original_code`, `proposed_code` and `patch_filename` to
`analyze_migration` to get the patch review inside the same report.

## Report format

```jsonc
{
  "summary": {
    "total_changes": 2,          // output for the bundled samples
    "breaking_changes": 2,
    "affected_calls": 2,
    "migration_recommendations": 2
  },
  "changes":        [ /* every detected API change, with evidence */ ],
  "impact_analysis":[ /* each change with the code locations it affects */ ],
  "migration_plan": [ /* recommendation + patch_action per change */ ],
  "patch_review":   { /* only when a patch was supplied */ }
}
```

## Project layout

```
ChangePilot/
├── backend/
│   ├── app/                 # core library
│   ├── samples/             # example OpenAPI specs (v1 → v2)
│   ├── tests/               # pytest suite
│   ├── sample_client.py     # example client used by the samples
│   ├── pyproject.toml       # packaging and the `changepilot` command
│   ├── requirements.txt
│   └── requirements-dev.txt
├── skill/changepilot/       # agent skill (SKILL.md)
├── .github/workflows/       # CI
├── CHANGELOG.md
├── CONTRIBUTING.md
├── ROADMAP.md
└── LICENSE
```

## Safety model

- **Static only.** Your code is parsed, never imported or executed.
- **Never applied.** Patches are previews; `applied` and
  `original_modified` are always `False`, and the policy blocks any patch
  that claims otherwise.
- **Honest about limits.** Every patch result carries
  `semantic_correctness_verified: False` — passing syntax and policy checks
  does not mean the migration is correct. A human must review it.
- **No guessing.** For a removed endpoint, ChangePilot asks for a manual
  replacement instead of inventing one.

## Limitations

- Only Python client code is analyzed.
- URLs containing variables are matched by their fixed parts, so
  `f"{BASE}/users/{user_id}"` matches `/users/{id}`. Calls whose path is
  completely unknown are listed under "NOT CHECKED".
- `$ref` is followed inside one file. Definitions in other files are listed
  under "NOT CHECKED".
- Changes to allowed values, formats, limits or `oneOf`/`anyOf` inside request
  and response bodies are listed under "NOT CHECKED", not explained.
- A definition used several times in one request or response is reported at
  the first place it appears.
- Login and security changes are not compared.
- Calls to a host the spec does not list are kept but marked "different host",
  because they may be a test server.
- There is no web UI yet — see the [roadmap](ROADMAP.md).

## Roadmap

See [ROADMAP.md](ROADMAP.md) for what is planned next and
[CHANGELOG.md](CHANGELOG.md) for what has been built so far.

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md)
before opening a pull request.

## License

ChangePilot is released under the [MIT License](LICENSE).
