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

Run `changepilot --version`. If the command is missing or older than 0.1.1,
install it (add `--force` to replace an older version) in an
isolated environment so it does not touch the user's project dependencies:

```bash
pipx install "git+https://github.com/avantiika-tech/ChangePilot.git@v0.1.1#subdirectory=backend"
# or, with uv:
uv tool install "git+https://github.com/avantiika-tech/ChangePilot.git@v0.1.1#subdirectory=backend"
```
Do not compare the specs by hand instead of running ChangePilot. If it is not
installed, ask to install it before giving any results. If the user declines,
you may compare by hand, but say clearly that ChangePilot was not used.

Ask before installing. If neither `pipx` nor `uv` is available, tell the user
and suggest installing one of them rather than installing into the project's
own environment.

The install downloads ChangePilot v0.1.1 (MIT license) from GitHub and its one
dependency, PyYAML, from PyPI. Tell the user this when you ask. After that,
ChangePilot works offline: it sends nothing anywhere and needs no API keys.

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
changepilot analyze OLD_SPEC NEW_SPEC PROJECT_DIR --fail-on never
```

`PROJECT_DIR` is the Python code that calls the API (default: current
directory). Exit code `2` means bad input (missing file, invalid spec);
report the error message.

The report lists, in this order:
- `NOT CHECKED`: what ChangePilot could not check. Always tell the user about
  these, above all any line starting with "YOUR CODE". If this section is
  present, never say that nothing breaks.
- Breaking changes that hit the user's code, in full, with `file:line`.
- `Looks already handled`: calls that seem to follow a change already. Open
  each one and confirm that the value it sends is right.
- Other breaking changes, one line each.
- The number of non-breaking changes. Add `--all` only if the user wants them.

Use `--json` only when a program needs the result. On large APIs it is too
long to read.

## 4. Report to the user

Lead with what matters:
1. Breaking changes that hit their code: each with `file:line`, what changed
   and the recommendation.
2. Anything under `NOT CHECKED` that concerns their code.
3. Breaking changes with no affected calls found, briefly. Say these may still
   matter if some calls could not be matched.
4. How many non-breaking changes there are.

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
  listed in `NOT CHECKED`.
- Only added, newly required and removed parameters or top-level body fields
  can be recognized as handled. Other fixes, such as a converted type, stay
  listed after they are made, so check the code before calling them open.
- A call marked "different host" goes to a host the spec does not list. Ask the
  user whether it is the same API, for example a test server.
- Nested fields are shown as `address.city`, list items as `tags[]` and the
  whole body as `(body)`.
- `$ref` definitions in other files, and changes to allowed values, formats,
  limits or `oneOf`/`anyOf` in bodies, are only listed in `NOT CHECKED`.
- `httpx`/`aiohttp` sessions with a `base_url` are not yet resolved.
