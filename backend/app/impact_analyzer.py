
import ast
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlparse

from app.sent_values import describe_handled, find_sent_values
from app.servers import is_other_host, make_base_path_regex, make_path_regex
from app.url_resolver import UNKNOWN, UrlResolver, make_url_pattern

HTTP_METHODS = {
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "options",
    "head",
}

# Names that hold plain data, so `.get("/x")` on them is not a request.
DATA_NAMES = {
    "cache", "config", "cookies", "data", "environ", "headers", "kwargs",
    "mapping", "params", "payload", "settings",
}

IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
}


def _get_call_name(node: ast.AST) -> str:
    """Return the dotted name of a function or method call."""
    if isinstance(node, ast.Name):
        return node.id

    if isinstance(node, ast.Attribute):
        prefix = _get_call_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr

    return ""


def _get_string_value(node: ast.AST) -> str | None:
    """Return a string literal's value, if available."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value

    return None


def _get_url_argument(node: ast.Call) -> ast.AST | None:
    """Return the part of an HTTP call that holds its URL."""
    method_name = _get_call_name(node.func).rsplit(".", 1)[-1].lower()
    position = 1 if method_name == "request" else 0

    if len(node.args) > position:
        return node.args[position]

    for keyword in node.keywords:
        if keyword.arg in {"url", "uri"}:
            return keyword.value

    return None


def _is_request(node: ast.Call, text: str, resolver: UrlResolver) -> bool:
    """Return False for look-alikes such as dict.get() and @app.get()."""
    if resolver.is_decorator(node):
        return False

    # A full web address is always treated as a request.
    if re.match(r"https?://", text) or not isinstance(node.func, ast.Attribute):
        return True

    owner = node.func.value
    name = _get_call_name(owner).rsplit(".", 1)[-1].lower()
    return name not in DATA_NAMES and not resolver.holds_data(owner)


def _extract_http_method(node: ast.Call) -> str | None:
    """Extract the HTTP method represented by a common HTTP call."""
    call_name = _get_call_name(node.func)
    method_name = call_name.rsplit(".", 1)[-1].lower()

    if method_name in HTTP_METHODS:
        return method_name.upper()

    if method_name == "request":
        if node.args:
            method = _get_string_value(node.args[0])
            if method:
                return method.upper()

        for keyword in node.keywords:
            if keyword.arg == "method":
                method = _get_string_value(keyword.value)
                if method:
                    return method.upper()

    return None


def _extract_static_params(node: ast.Call) -> dict[str, Any] | None:
    """Return params written as a dictionary; unknown values become None."""
    for keyword in node.keywords:
        if keyword.arg != "params" or not isinstance(keyword.value, ast.Dict):
            continue

        params = {}
        for key, value in zip(keyword.value.keys, keyword.value.values):
            if isinstance(key, ast.Constant):
                try:
                    params[key.value] = ast.literal_eval(value)
                except (ValueError, TypeError, SyntaxError):
                    params[key.value] = None
        return params

    return None


def analyze_python_file(
    file_path: str | Path,
    unreadable: list[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Analyze a Python file and find statically identifiable HTTP calls.

    Files that cannot be read are added to `unreadable`, if it is given.
    """
    path = Path(file_path)

    try:
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(path))
    except (OSError, SyntaxError, ValueError):
        if unreadable is not None:
            unreadable.append(str(path))
        return []

    resolver = UrlResolver(tree)
    findings: list[dict[str, Any]] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        method = _extract_http_method(node)
        if method is None:
            continue

        argument = _get_url_argument(node)
        text = UNKNOWN if argument is None else resolver.resolve(argument)
        if not _is_request(node, text, resolver):
            continue
        url = None if UNKNOWN in text else text

        finding = {
            "file": str(path),
            "line": node.lineno,
            "method": method,
            "url": url,
            "call": _get_call_name(node.func),
        }

        if url is None:
            url_pattern = make_url_pattern(text)
            if url_pattern is not None:
                finding["url_pattern"] = url_pattern

        params = _extract_static_params(node)
        if params is not None:
            finding["params"] = params

        finding["sent"] = find_sent_values(node, text, tree, resolver)
        findings.append(finding)

    return findings


def analyze_python_project(
    project_path: str | Path,
    unreadable: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Analyze Python files throughout a project, skipping common generated folders."""
    root = Path(project_path)
    findings: list[dict[str, Any]] = []

    if not root.exists():
        return findings

    for file_path in root.rglob("*.py"):
        if any(part in IGNORED_DIRS for part in file_path.parts):
            continue

        findings.extend(analyze_python_file(file_path, unreadable))

    return findings


def match_changes_to_calls(
    changes: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    servers: set[tuple[str, str]] = frozenset(),
) -> list[dict[str, Any]]:
    """Match API changes to Python calls using method, path, and query parameters."""
    results = []
    base_path = make_base_path_regex(servers)

    for change in changes:
        method = change.get("method", "").upper()
        api_path = change.get("path", "")
        evidence = change.get("evidence", {})

        pattern = make_path_regex(api_path).rstrip("/")
        pattern = f"^{base_path}{pattern}/?$"

        affected_calls = []

        for finding in findings:
            if finding.get("method", "").upper() != method:
                continue

            url = finding.get("url") or finding.get("url_pattern")
            if not isinstance(url, str) or not url:
                continue

            parsed_url = urlparse(url)

            if not re.match(pattern, parsed_url.path):
                continue

            
            affected_call = {
                "file": finding.get("file"),
                "line": finding.get("line"),
                "call": finding.get("call"),
                "url": url,
                "match_evidence": {
                    "http_method_matches": True,
                    "api_path": api_path,
                    "matched_request_path": parsed_url.path,
                },
            }

            if is_other_host(parsed_url.netloc, servers):
                affected_call["different_host"] = True

            parameter_evidence = change.get("evidence", {})

            if parameter_evidence.get("in") == "path":
                affected_call["parameter_evidence"] = {
                    "parameter": parameter_evidence.get("parameter"),
                    "location": "path",
                    "old_type": parameter_evidence.get("old_type"),
                    "new_type": parameter_evidence.get("new_type"),
                }

            # Check whether a newly required query parameter is supplied.
            if (
                change.get("type") == "added_parameter"
                and evidence.get("in") == "query"
                and evidence.get(
                    "required",
                    evidence.get("new_required"),
                ) is True
            ):
                parameter_name = evidence.get("parameter")

                present_names = {
                    name
                    for name, _ in parse_qsl(
                        parsed_url.query,
                        keep_blank_values=True,
                    )
                }

                params = finding.get("params")
                if isinstance(params, dict):
                    present_names.update(
                        key for key in params if isinstance(key, str)
                    )

                if isinstance(parameter_name, str) and parameter_name:
                    affected_call["required_parameter"] = parameter_name
                    affected_call["parameter_location"] = evidence.get("in", "query")

                    if parameter_name in present_names:
                        affected_call["parameter_status"] = "present"
                        affected_call["parameter_source"] = (
                            "params_dict"
                            if isinstance(params, dict) and parameter_name in params
                            else "url_query"
                        )
                    else:
                        affected_call["parameter_status"] = "missing_from_literal_url"
                        affected_call["parameter_source"] = None

            handled = describe_handled(change, finding.get("sent"))
            if handled is not None:
                affected_call["handled"] = handled

            affected_calls.append(affected_call)

        results.append(
            {
                "change": change,
                "affected_calls": affected_calls,
                "potential_impact_count": len(affected_calls),
            }
        )

    return results
