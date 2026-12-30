# changepilot

Find which Python HTTP calls break when an OpenAPI spec changes, and get a
migration plan. Static analysis only: your code is never executed or modified.

```bash
pip install .          # from this backend/ folder
changepilot analyze old.yaml new.yaml path/to/project
changepilot analyze old.yaml new.yaml path/to/project --json
changepilot review-patch client.py client_fixed.py
```

See the [project README](https://github.com/avantiika-tech/ChangePilot#readme)
for details, the report format and current limitations.
