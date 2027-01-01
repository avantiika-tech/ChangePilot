import json

import pytest

from app.cli import main
from app.impact_analyzer import analyze_python_file
from app.migration_pipeline import analyze_migration


def run(tmp_path, code, server="https://api.example.com/v1", new_server=None):
    def spec(url, kind):
        return {
            "openapi": "3.0.0",
            "servers": [{"url": url}],
            "paths": {
                "/users/{id}": {
                    "get": {
                        "parameters": [
                            {"name": "id", "in": "path", "schema": {"type": kind}}
                        ]
                    }
                }
            },
        }

    project = tmp_path / "project"
    project.mkdir()
    (project / "client.py").write_text(code, encoding="utf-8")
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text(json.dumps(spec(server, "integer")))
    new.write_text(json.dumps(spec(new_server or server, "string")))
    return analyze_migration(old, new, project), (old, new, project)


@pytest.mark.parametrize(
    "call, count",
    [
        ('requests.get("https://api.example.com/v1/users/1")', 1),
        ('requests.get(f"{BASE}/v1/users/{user_id}")', 1),
        ('client.get("/users/1")', 1),
        ('requests.get("https://api.example.com/v2/users/1")', 0),
        ('requests.get("https://api.example.com/v1/orders/1")', 0),
    ],
)
def test_base_path(tmp_path, call, count):
    report, _ = run(tmp_path, call + "\n")
    assert report["summary"]["affected_calls"] == count


def test_base_path_with_variable(tmp_path):
    report, _ = run(
        tmp_path,
        'requests.get("https://eu.example.com/v3/users/1")\n',
        server="https://{region}.example.com/{version}",
    )
    call = report["impact_analysis"][0]["affected_calls"][0]
    assert "different_host" not in call


def test_other_host_is_kept_but_marked(tmp_path, capsys):
    report, paths = run(tmp_path, 'requests.get("https://other.com/users/1")\n')
    assert report["impact_analysis"][0]["affected_calls"][0]["different_host"]
    main(["analyze", *map(str, paths)])
    assert "different host" in capsys.readouterr().out


def test_changed_server_is_reported(tmp_path):
    report, _ = run(
        tmp_path,
        'requests.get("https://api.example.com/v1/users/1")\n',
        new_server="https://api.example.com/v2",
    )
    assert report["summary"]["affected_calls"] == 1
    assert "api.example.com/v1 to api.example.com/v2" in report["not_checked"][0]


@pytest.mark.parametrize(
    "code, count",
    [
        ('routes = {}\nroutes.get("/users/1")\n', 0),
        ('reply = requests.post(u).json()\nreply.get("/users/1")\n', 1),
        ('os.environ.get("/users/1")\n', 0),
        ('self.cache.get(f"/users/{user_id}")\n', 0),
        ('@app.get("/users/{id}")\ndef show(): pass\n', 0),
        ('client.get("/users/1")\n', 1),
        ('self.get(f"/users/{user_id}")\n', 1),
        ('x = {}\nx = make_client()\nx.get("/users/1")\n', 1),
        ('data = make_client()\ndata.get("https://a.com/users/1")\n', 1),
    ],
)
def test_ignores_calls_that_are_not_requests(tmp_path, code, count):
    file = tmp_path / "client.py"
    file.write_text(code, encoding="utf-8")
    assert len(analyze_python_file(file)) == count


def test_reads_file_with_bom_and_reports_broken_file(tmp_path):
    report, (old, new, project) = run(tmp_path, "")
    (project / "bom.py").write_text(
        'requests.get("https://api.example.com/v1/users/1")\n',
        encoding="utf-8-sig",
    )
    (project / "broken.py").write_text("def (:\n")
    report = analyze_migration(old, new, project)
    assert report["summary"]["affected_calls"] == 1
    assert "broken.py" in report["not_checked"][0]
