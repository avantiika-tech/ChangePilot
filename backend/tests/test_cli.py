import json
import subprocess
import sys
from pathlib import Path

import pytest

from app import __version__
from app.cli import EXIT_FINDINGS, EXIT_INPUT_ERROR, EXIT_OK, main


BACKEND = Path(__file__).resolve().parents[1]
SAMPLES = BACKEND / "samples"
OLD_SPEC = str(SAMPLES / "v1.yaml")
NEW_SPEC = str(SAMPLES / "v2.yaml")


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def client_project(tmp_path: Path) -> Path:
    _write(
        tmp_path / "client.py",
        'import requests\n'
        'requests.get("https://api.example.com/users/123")\n',
    )
    return tmp_path


# --- analyze: output ------------------------------------------------------


def test_analyze_text_output_lists_affected_code(client_project, capsys):
    code = main(["analyze", OLD_SPEC, NEW_SPEC, str(client_project)])
    out = capsys.readouterr().out

    assert code == EXIT_FINDINGS
    assert "Breaking changes:   2" in out
    assert "client.py:2" in out
    assert "[BREAKING] GET /users/{id}" in out
    assert "never edits your code" in out


def test_analyze_json_output_is_full_report(client_project, capsys):
    code = main(["analyze", OLD_SPEC, NEW_SPEC, str(client_project), "--json"])
    report = json.loads(capsys.readouterr().out)

    assert code == EXIT_FINDINGS
    assert report["summary"]["breaking_changes"] == 2
    assert report["summary"]["affected_calls"] == 2
    assert {step["patch_action"] for step in report["migration_plan"]} == {
        "inspect_parameter_requirements",
        "inspect_and_convert_value",
    }


def test_analyze_identical_specs_reports_nothing(client_project, capsys):
    code = main(["analyze", OLD_SPEC, OLD_SPEC, str(client_project)])
    out = capsys.readouterr().out

    assert code == EXIT_OK
    assert "No API changes detected" in out


def test_analyze_accepts_json_specs(tmp_path, client_project, capsys):
    import yaml

    old_json = _write(
        tmp_path / "old.json",
        json.dumps(yaml.safe_load(Path(OLD_SPEC).read_text(encoding="utf-8"))),
    )
    new_json = _write(
        tmp_path / "new.json",
        json.dumps(yaml.safe_load(Path(NEW_SPEC).read_text(encoding="utf-8"))),
    )

    code = main(["analyze", str(old_json), str(new_json), str(client_project)])

    assert code == EXIT_FINDINGS
    assert "Breaking changes:   2" in capsys.readouterr().out


# --- analyze: exit codes ---------------------------------------------------


def test_fail_on_never_always_exits_zero(client_project, capsys):
    code = main(
        ["analyze", OLD_SPEC, NEW_SPEC, str(client_project), "--fail-on", "never"]
    )
    capsys.readouterr()
    assert code == EXIT_OK


def test_fail_on_affected_passes_when_no_code_is_hit(tmp_path, capsys):
    empty_project = tmp_path / "empty"
    empty_project.mkdir()

    breaking = main(["analyze", OLD_SPEC, NEW_SPEC, str(empty_project)])
    affected = main(
        ["analyze", OLD_SPEC, NEW_SPEC, str(empty_project), "--fail-on", "affected"]
    )
    capsys.readouterr()

    assert breaking == EXIT_FINDINGS
    assert affected == EXIT_OK


def test_fail_on_affected_fails_when_code_is_hit(client_project, capsys):
    code = main(
        ["analyze", OLD_SPEC, NEW_SPEC, str(client_project), "--fail-on", "affected"]
    )
    capsys.readouterr()
    assert code == EXIT_FINDINGS


# --- analyze: input errors -------------------------------------------------


def test_missing_spec_is_input_error(client_project, capsys):
    code = main(["analyze", "missing.yaml", NEW_SPEC, str(client_project)])
    err = capsys.readouterr().err

    assert code == EXIT_INPUT_ERROR
    assert "Old spec not found" in err


def test_missing_project_is_input_error(tmp_path, capsys):
    code = main(["analyze", OLD_SPEC, NEW_SPEC, str(tmp_path / "nope")])
    err = capsys.readouterr().err

    assert code == EXIT_INPUT_ERROR
    assert "Project directory not found" in err


def test_spec_without_paths_is_input_error(tmp_path, client_project, capsys):
    bad = _write(tmp_path / "bad.yaml", "openapi: 3.0.0\ninfo: {}\n")

    code = main(["analyze", str(bad), NEW_SPEC, str(client_project)])

    assert code == EXIT_INPUT_ERROR
    assert "paths" in capsys.readouterr().err


def test_unparseable_spec_is_input_error(tmp_path, client_project, capsys):
    bad = _write(tmp_path / "bad.yaml", "paths: [unclosed\n")

    code = main(["analyze", str(bad), NEW_SPEC, str(client_project)])

    assert code == EXIT_INPUT_ERROR
    assert "Could not parse spec" in capsys.readouterr().err


def test_missing_subcommand_exits_with_usage_error():
    with pytest.raises(SystemExit) as excinfo:
        main([])
    assert excinfo.value.code == 2


# --- review-patch ------------------------------------------------------------


def test_review_patch_ready_for_review(tmp_path, capsys):
    original = _write(tmp_path / "client.py", "x = 1\n")
    proposed = _write(tmp_path / "client_fixed.py", "x = 2\n")

    code = main(["review-patch", str(original), str(proposed)])
    out = capsys.readouterr().out

    assert code == EXIT_OK
    assert "READY FOR REVIEW" in out
    assert "--- a/client.py" in out
    assert "+x = 2" in out
    assert "Nothing was applied" in out
    # The original file is never touched.
    assert original.read_text(encoding="utf-8") == "x = 1\n"


def test_review_patch_blocks_invalid_syntax(tmp_path, capsys):
    original = _write(tmp_path / "client.py", "x = 1\n")
    proposed = _write(tmp_path / "client_fixed.py", "x = (\n")

    code = main(["review-patch", str(original), str(proposed), "--json"])
    result = json.loads(capsys.readouterr().out)

    assert code == EXIT_FINDINGS
    assert result["ready_for_review"] is False
    assert result["semantic_correctness_verified"] is False


def test_review_patch_blocks_no_changes(tmp_path, capsys):
    original = _write(tmp_path / "client.py", "x = 1\n")
    proposed = _write(tmp_path / "client_fixed.py", "x = 1\n")

    code = main(["review-patch", str(original), str(proposed)])
    out = capsys.readouterr().out

    assert code == EXIT_FINDINGS
    assert "BLOCKED" in out
    assert "no changes" in out


def test_review_patch_missing_file_is_input_error(tmp_path, capsys):
    original = _write(tmp_path / "client.py", "x = 1\n")

    code = main(["review-patch", str(original), str(tmp_path / "nope.py")])

    assert code == EXIT_INPUT_ERROR
    assert "Proposed file not found" in capsys.readouterr().err


# --- module entry point ------------------------------------------------------


def test_python_dash_m_app_runs_cli():
    result = subprocess.run(
        [sys.executable, "-m", "app", "--version"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert __version__ in result.stdout
