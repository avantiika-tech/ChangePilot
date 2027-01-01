import pytest

from app.impact_analyzer import analyze_python_file, match_changes_to_calls


CHANGE = {
    "type": "parameter_type_changed",
    "method": "GET",
    "path": "/users/{id}",
    "breaking": True,
}


def analyze(tmp_path, code):
    file = tmp_path / "client.py"
    file.write_text(code, encoding="utf-8")
    findings = analyze_python_file(file)
    return findings, match_changes_to_calls([CHANGE], findings)[0]


@pytest.mark.parametrize(
    "url",
    [
        'f"https://api.example.com/users/{user_id}"',
        'f"{BASE}/users/{user_id}"',
        'f"{self.base}/users/{user_id}"',
        'f"{API_HOST}:8000/users/{user_id}"',
        'BASE + "/users/" + str(user_id)',
        'os.environ["API"] + "/users/" + user_id',
        '"https://api.example.com/users/{}".format(user_id)',
        '"https://api.example.com/users/%s" % user_id',
        'f"/users/{user_id}?verbose={flag}"',
    ],
)
def test_matches_url_with_variable(tmp_path, url):
    code = (
        'BASE = "https://api.example.com"\n'
        "def load(self, user_id, flag):\n"
        f"    return requests.get({url})\n"
    )
    findings, result = analyze(tmp_path, code)
    assert findings[0]["url"] is None
    assert result["potential_impact_count"] == 1


@pytest.mark.parametrize(
    "url",
    [
        "url",
        'f"{BASE}/{path}"',
        'f"{BASE}/orders/{user_id}"',
        'f"{BASE}/users/{user_id}/posts"',
    ],
)
def test_does_not_match_other_or_unknown_urls(tmp_path, url):
    code = (
        'BASE = "https://api.example.com"\n'
        "def load(url, path, user_id):\n"
        f"    return requests.get({url})\n"
    )
    assert analyze(tmp_path, code)[1]["potential_impact_count"] == 0


def test_same_variable_name_in_two_functions(tmp_path):
    code = (
        "def users(user_id):\n"
        '    url = f"https://api.example.com/users/{user_id}"\n'
        "    return requests.get(url)\n"
        "def orders():\n"
        '    url = "https://api.example.com/orders"\n'
        "    return requests.get(url)\n"
    )
    calls = analyze(tmp_path, code)[1]["affected_calls"]
    assert [call["line"] for call in calls] == [3]


def test_url_built_in_steps(tmp_path):
    code = (
        "def load(user_id):\n"
        '    url = "https://api.example.com"\n'
        '    url += "/users/"\n'
        "    url += user_id\n"
        "    return requests.get(url)\n"
    )
    assert analyze(tmp_path, code)[1]["potential_impact_count"] == 1


def test_does_not_guess_between_branches(tmp_path):
    code = (
        "def load(old):\n"
        "    if old:\n"
        '        url = "https://api.example.com/users/1"\n'
        "    else:\n"
        '        url = "https://api.example.com/orders/1"\n'
        "    return requests.get(url)\n"
    )
    findings, result = analyze(tmp_path, code)
    assert result["potential_impact_count"] == 0
    assert "url_pattern" not in findings[0]


def test_params_with_variable_value_count_as_present(tmp_path):
    findings, _ = analyze(
        tmp_path,
        'requests.get("https://a.com/users/1", params={"include": value})\n',
    )
    assert findings[0]["params"] == {"include": None}