from app.cli import main
from app.unchecked import find_unchecked


def make_spec(operation=None):
    return {"openapi": "3.0.0", "paths": {"/users": {"post": operation or {}}}}


def body(schema):
    return {"requestBody": {"content": {"application/json": {"schema": schema}}}}


def test_simple_specs_have_no_warnings():
    assert find_unchecked(make_spec(), make_spec(), []) == []


def test_warns_about_ref():
    spec = make_spec(body({"$ref": "#/components/schemas/User"}))
    assert "$ref" in find_unchecked(make_spec(), spec, [])[0]


def test_warns_about_arrays():
    spec = make_spec(body({"type": "array", "items": {"type": "string"}}))
    assert "nested" in find_unchecked(spec, spec, [])[0]


def test_warns_about_swagger_and_security():
    spec = {"swagger": "2.0", "paths": {}, "security": [{"key": []}]}
    assert len(find_unchecked(spec, spec, [])) == 2


def test_warns_about_runtime_url_but_not_dict_get():
    findings = [
        {"file": "a.py", "line": 3, "call": "requests.get", "url": None},
        {"file": "a.py", "line": 9, "call": "data.get", "url": None},
    ]
    warnings = find_unchecked(make_spec(), make_spec(), findings)
    assert len(warnings) == 1
    assert "1 HTTP call(s)" in warnings[0]
    assert "a.py:3" in warnings[0]


def test_cli_does_not_give_false_all_clear(tmp_path, capsys):
    spec = tmp_path / "spec.yaml"
    spec.write_text("openapi: 3.0.0\npaths: {}\nsecurity: []\n")
    main(["analyze", str(spec), str(spec), str(tmp_path)])
    output = capsys.readouterr().out
    assert "NOT CHECKED" in output
    assert "parts that were checked" in output