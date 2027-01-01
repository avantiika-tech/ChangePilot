---
name: changepilot
description: Find which Python HTTP calls break when an OpenAPI spec changes, and plan the migration. Use when the user upgrades to a new version of an API, receives a new or changed OpenAPI/Swagger spec, asks "what breaks if we move to API v2", or wants to check client code against an updated API contract. Python client code only.
---

# ChangePilot: OpenAPI migration check

ChangePilot compares two versions of an OpenAPI spec, statically finds the
Python HTTP calls (`requests`, `client.request(...)`, and similar) that hit
the changed endpoints, and produces a migration plan. It never runs or edits
the user's code.

## 1. Make sure the CLI is available

Run `changepilot --version`. If the command is missing, install it in an
isolated environment so it does not touch the user's project dependencies:

```bash
pipx install "git+https://github.com/avantiika-tech/ChangePilot.git#subdirectory=backend"
# or, with uv:
uv tool install "git+https://github.com/avantiika-tech/ChangePilot.git#subdirectory=backend"
```
Do not compare the specs by hand instead of running ChangePilot. If it is not
installed, ask to install it before giving any results. If the user declines,
you may compare by hand, but say clearly that ChangePilot was not used.

Ask before installing. If neither `pipx` nor `uv` is available, tell the user
and suggest installing one of them rather than installing into the project's
own environment.

## 2. Find the two specs

You need the **old** and **new** spec files (YAML or JSON).

- If the user gave both, use them.
- If only the new spec changed in the repo, get the old one from git, for
  example `git show HEAD~1:openapi.yaml > /tmp/old_openapi.yaml` or
  `git show main:openapi.yaml > ...` when reviewing a branch.
- If the new spec is published online and the user asks for it, download it
  to a temporary file first.
- If you cannot tell which files to compare, ask. Do not guess.

## 3. Run the analysis

```bash
changepilot analyze OLD_SPEC NEW_SPEC PROJECT_DIR --json --fail-on never
```

`PROJECT_DIR` is the Python code that calls the API (default: current
directory). Use `--json` so you can read the full report. Exit code `2`
means bad input (missing file, invalid spec); report the error message.

The JSON report contains:
- `summary`: counts of changes, breaking changes and affected calls
- `migration_plan`: one entry per change, with `change_type`, `breaking`,
- `not_checked`: plain-language warnings about anything ChangePilot could not
  check. Always tell the user about these. If this list is not empty, never
  say that nothing breaks.
  `method`, `path`, `summary`, `evidence`, `affected_calls`
  (each with `file` and `line`), `recommendation` and `patch_action`

## 4. Report to the user

Lead with what matters:
1. Breaking changes that hit their code: each with `file:line`, what changed
   (quote the `evidence`) and the recommendation.
2. Breaking changes with no affected calls found. Say these may still matter,
   because ChangePilot cannot see dynamically built URLs.
3. Non-breaking changes, briefly.

Open each affected file at the reported line and describe the actual call
in context, rather than repeating the report verbatim.

## 5. Proposing fixes (only if the user asks)

Follow each entry's `patch_action`:

| patch_action | What to do |
| --- | --- |
| `manual_replacement_required` | The endpoint was removed. Do **not** invent a replacement; show what the new spec offers and ask the user. |
| `supply_value_from_application_data` / `inspect_parameter_requirements` | A parameter is now required or new. Find where a real value comes from; never hardcode a placeholder. |
| `inspect_and_convert_value` | A type changed. Convert explicitly and point out any lossy conversion. |
| `inspect_and_remove_parameter` | Stop sending the removed parameter, then check related logic. |
| `manual_review_required` | Explain the change and let the user decide. |

Before editing any file, check the fix:

1. Write the proposed version to a **copy** (e.g. `client_proposed.py`).
2. Run `changepilot review-patch client.py client_proposed.py`.
3. Show the user the diff. If the result is `BLOCKED`, fix the problem it
   names and review again.
4. Apply the change to the real file only after the user approves, then
   delete the copy.

`READY FOR REVIEW` only means the fix is valid Python and touches the right
file. It does not prove the migration is correct, so say so, and suggest
running the project's tests.

## Limitations to mention when relevant

- Python client code only.
- URLs containing variables are matched by their fixed parts and shown with
  `{*}` for the unknown part. Calls whose path is completely unknown are
  listed in `not_checked`.
- A call marked `different_host` goes to a host the spec does not list. Ask the
  user whether it is the same API, for example a test server.
- Nested fields are shown as `address.city`, list items as `tags[]` and the
  whole body as `(body)`.
- `$ref` definitions in other files, and changes to allowed values, formats,
  limits or `oneOf`/`anyOf` in bodies, are only listed in `not_checked`.
- `httpx`/`aiohttp` sessions with a `base_url` are not yet resolved.
