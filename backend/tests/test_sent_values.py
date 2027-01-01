import json
import textwrap

import pytest

from app.cli import main
from app.impact_analyzer import analyze_python_file, match_changes_to_calls


def handled(tmp_path, code, **change):
    path = tmp_path / "client.py"
    path.write_text("import requests\nimport httpx\n" + textwrap.dedent(code))
    evidence = {"parameter": "shop", "in": "query"}
    change = {
        "type": "added_parameter",
        "breaking": True,
        "method": "GET",
        "path": "/books",
        "evidence": evidence,
        **change,
    }
    calls = match_changes_to_calls([change], analyze_python_file(path))[0]
    assert len(calls["affected_calls"]) == 1
    return calls["affected_calls"][0].get("handled")


URL = "https://a.test/books"


@pytest.mark.parametrize(
    "code",
    [
        f'requests.get("{URL}", params={{"shop": "main"}})',
        f'requests.get("{URL}", params=dict(shop="main"))',
        f'requests.get("{URL}?shop=main")',
        f'requests.get(f"{URL}?shop={{shop}}")',
        f'requests.get("{URL}", params={{**base, "shop": "main"}})',
        f'client.get("{URL}", params={{"shop": "main"}})',
        f"""
        def books(shop: str):
            params = {{"shop": shop}}
            return requests.get("{URL}", params=params)
        """,
    ],
)
def test_sent_parameter_is_handled(tmp_path, code):
    assert "already sends 'shop'" in handled(tmp_path, code)


@pytest.mark.parametrize(
    "code",
    [
        f'requests.get("{URL}")',
        f'requests.get("{URL}", params={{"Shop": "main"}})',
        f'requests.get("{URL}", params={{"shop": None}})',
        f'requests.get("{URL}", params={{"shop": x if y else None}})',
        f'requests.get("{URL}", params={{"shop": os.environ.get("SHOP")}})',
        f'requests.get("{URL}", params={{"shop": "main", **other}})',
        f'requests.get("{URL}", params={{name: "main"}})',
        f'requests.get("{URL}", headers={{"shop": "main"}})',
        f'requests.get("{URL}", params=params)',
        f'httpx.get("{URL}?shop=main", params={{"page": 1}})',
        f"""
        def books(shop=None):
            return requests.get("{URL}", params={{"shop": shop}})
        """,
        f"""
        def books(shop: str | None):
            return requests.get("{URL}", params={{"shop": shop}})
        """,
        f"""
        def books():
            shop = None
            return requests.get("{URL}", params={{"shop": shop}})
        """,
        f"""
        def books():
            params = {{"shop": "main"}}
            params.pop("shop")
            return requests.get("{URL}", params=params)
        """,
        f"""
        def books():
            params = {{"shop": "main"}}
            change(params)
            return requests.get("{URL}", params=params)
        """,
        f"""
        def books():
            params = {{"shop": "main"}}
            copy = params
            del copy["shop"]
            return requests.get("{URL}", params=params)
        """,
        f"""
        def books(x):
            if x:
                params = {{"shop": "main"}}
            return requests.get("{URL}", params=params)
        """,
        f"""
        def books(params):
            if not params:
                params = {{"shop": "main"}}
            return requests.get("{URL}", params=params)
        """,
    ],
)
def test_unproven_parameter_stays_reported(tmp_path, code):
    assert handled(tmp_path, code) is None


def body_change(kind, name="zip"):
    return {"type": kind, "method": "POST", "evidence": {"property": name}}


def test_required_body_property(tmp_path):
    change = body_change("request_body_property_became_required")
    sent = f'requests.post("{URL}", json={{"zip": "1"}})'
    missing = f'requests.post("{URL}", json={{"city": "x"}})'
    both = f'requests.post("{URL}", json={{"zip": "1"}}, data=other)'
    assert "already sends 'zip'" in handled(tmp_path, sent, **change)
    assert handled(tmp_path, missing, **change) is None
    assert handled(tmp_path, both, **change) is None

    nested = body_change("request_body_property_added", "address.zip")
    assert handled(tmp_path, sent, **nested) is None


@pytest.mark.parametrize(
    "call, is_handled",
    [
        (f'requests.post("{URL}", json={{"city": "x"}})', True),
        (f'requests.post("{URL}")', True),
        (f'requests.post("{URL}", json={{"zip": "1"}})', False),
        (f'requests.post("{URL}", json={{"zip": None}})', False),
        (f'requests.post("{URL}", json={{"city": "x", **other}})', False),
        (f'requests.post("{URL}", json=payload)', False),
        (f'requests.post("{URL}", {{"zip": "1"}})', False),
        (f'requests.post("{URL}", **options)', False),
        (f'requests.post("{URL}", content=raw)', False),
        (f'client.post("{URL}", json={{"city": "x"}})', False),
    ],
)
def test_removed_body_property(tmp_path, call, is_handled):
    change = body_change("request_body_property_removed")
    assert (handled(tmp_path, call, **change) is not None) is is_handled


def test_removed_parameter_hidden_in_unknown_url(tmp_path):
    change = {"type": "removed_parameter"}
    assert handled(tmp_path, f'requests.get("{URL}")', **change)
    assert handled(tmp_path, f'requests.get(f"{URL}?{{q}}")', **change) is None
    code = f'requests = make_client()\nrequests.get("{URL}")'
    assert handled(tmp_path, code, **change) is None


def test_header_names_ignore_case(tmp_path):
    change = {"evidence": {"parameter": "X-Shop", "in": "header"}}
    code = f'requests.get("{URL}", headers={{"x-shop": "main"}})'
    assert "already sends" in handled(tmp_path, code, **change)
    assert handled(tmp_path, f'requests.get("{URL}")', **change) is None


def test_type_change_is_never_handled(tmp_path):
    code = f'requests.get("{URL}", params={{"shop": "main"}})'
    assert handled(tmp_path, code, type="parameter_type_changed") is None


def test_report_moves_fixed_calls_but_still_shows_them(tmp_path, capsys):
    def spec(*names):
        parameters = [
            {"name": name, "in": "query", "required": True} for name in names
        ]
        return {"paths": {"/books": {"get": {"parameters": parameters}}}}

    (tmp_path / "old.json").write_text(json.dumps(spec()))
    (tmp_path / "new.json").write_text(json.dumps(spec("shop")))
    client = tmp_path / "client.py"
    command = [
        "analyze", str(tmp_path / "old.json"), str(tmp_path / "new.json"),
        str(tmp_path), "--fail-on", "affected",
    ]

    fixed = f'client.get("{URL}", params={{"shop": "main"}})\n'
    client.write_text(fixed)
    assert main(command) == 0
    out = capsys.readouterr().out
    assert "Affected calls:     1 (0 by breaking changes)" in out
    assert "Looks already handled (please confirm):" in out
    assert "client.py:1 already sends 'shop'" in out

    client.write_text(fixed + f'client.get("{URL}")\n')
    assert main(command) == 1
    out = capsys.readouterr().out
    assert "Affected calls:     2 (1 by breaking changes)" in out
    assert "1. [BREAKING] GET /books" in out
    assert "client.py:1" in out and "client.py:2" in out
