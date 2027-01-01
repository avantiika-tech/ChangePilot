import json

import pytest

from app.cli import main
from app.diff_engine import compare_specs


def spec(**query):
    def get(path_id):
        return {
            "get": {
                "parameters": [
                    {"name": name, "in": "query", **value}
                    for name, value in query.items()
                ],
            }
        }

    return {"openapi": "3.0.0", "paths": {"/users": get(1), "/orders": get(2)}}


def report(tmp_path, capsys, old, new, *options):
    (tmp_path / "client.py").write_text('client.get("/users")\n')
    paths = []
    for name, content in (("old.json", old), ("new.json", new)):
        (tmp_path / name).write_text(json.dumps(content))
        paths.append(str(tmp_path / name))
    main(["analyze", *paths, str(tmp_path), *options])
    return capsys.readouterr().out


OLD = spec(a={"schema": {"type": "integer"}}, b={"schema": {"type": "integer"}})
NEW = spec(
    a={"schema": {"type": "string"}},
    b={"schema": {"type": "string"}},
    c={"schema": {"type": "string"}},
)


def test_report_leads_with_affected_code(tmp_path, capsys):
    out = report(tmp_path, capsys, OLD, NEW)
    assert "Affected calls:     1 (1 by breaking changes)" in out
    assert "1. [BREAKING] GET /users" in out
    assert "  - GET /orders: Parameter 'a' type changed" in out
    assert "2 non-breaking change(s) not shown, 1 on endpoints" in out
    assert "'c'" not in out


def test_all_shows_every_change(tmp_path, capsys):
    out = report(tmp_path, capsys, OLD, NEW, "--all")
    assert "6. [non-breaking] GET /orders - added_parameter" in out
    assert "not shown" not in out


def test_unexplained_change_in_used_endpoint_comes_first(tmp_path, capsys):
    old = spec(a={"schema": {"type": "string"}})
    new = spec(a={"schema": {"type": "string", "maxLength": 5}})
    out = report(tmp_path, capsys, old, new)
    assert "YOUR CODE calls endpoints where 1 place(s)" in out
    assert "GET /users parameter a." in out
    assert out.index("GET /users parameter a") < out.index("GET /orders parameter a")


@pytest.mark.parametrize(
    "old, new, breaking",
    [
        (None, "int64", False),
        ("date", None, False),
        (None, "uuid", True),
        ("int64", "int32", True),
        ("date", "date-time", True),
    ],
)
def test_format_change(old, new, breaking):
    def with_format(value):
        return spec(a={"schema": {"type": "x", **({"format": value} if value else {})}})

    changes = compare_specs(with_format(old), with_format(new))
    assert [item["breaking"] for item in changes] == [breaking] * 2


def test_status_code_as_number_or_text_is_the_same():
    def with_status(code):
        return {"paths": {"/users": {"get": {"responses": {code: {}}}}}}

    assert compare_specs(with_status(200), with_status("200")) == []
