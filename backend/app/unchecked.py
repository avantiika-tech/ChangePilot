"""Find the parts of an analysis that ChangePilot could not check."""

from typing import Any

from app.diff_engine import get_operations, get_parameters
from app.impact_analyzer import match_changes_to_calls
from app.schema_resolver import ROOT, SchemaPair, find_refs, follow
from app.servers import get_servers


HTTP_CLIENT_WORDS = ("requests", "httpx", "aiohttp", "session", "client")

# Parameter schema keys that the diff engine already compares.
PARAMETER_KEYS = {"type", "format", "enum", "default"}


def _shorten(items: list[str]) -> str:
    """List the first five items and count the rest."""
    extra = len(items) - 5
    return ", ".join(items[:5]) + (f" and {extra} more" if extra > 0 else "")


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _find_other_changes(
    old_spec: dict[str, Any],
    new_spec: dict[str, Any],
) -> list[tuple[str, str, str]]:
    """Return (method, path, part) of changes the diff engine cannot describe."""
    places = []
    schemas = SchemaPair(old_spec, new_spec)
    old_operations = get_operations(old_spec)
    new_operations = get_operations(new_spec)

    for key in sorted(old_operations.keys() & new_operations.keys()):
        old, new = old_operations[key], new_operations[key]
        endpoint = (key[0].upper(), key[1])

        old_parameters, new_parameters = get_parameters(old), get_parameters(new)
        for parameter in old_parameters.keys() & new_parameters.keys():
            old_rest, new_rest = (
                {
                    name: value
                    for name, value in _as_dict(
                        parameters[parameter].get("schema")
                    ).items()
                    if name not in PARAMETER_KEYS
                }
                for parameters in (old_parameters, new_parameters)
            )
            if not schemas.same(old_rest, new_rest):
                places.append((*endpoint, f"parameter {parameter[1]}"))

        pairs = [("request", old.get("requestBody"), new.get("requestBody"))]
        old_responses = _as_dict(old.get("responses"))
        new_responses = _as_dict(new.get("responses"))
        for status in old_responses.keys() & new_responses.keys():
            pairs.append(
                (f"response {status}", old_responses[status], new_responses[status])
            )

        for part, old_part, new_part in pairs:
            old_content = _as_dict(_as_dict(old_part).get("content"))
            new_content = _as_dict(_as_dict(new_part).get("content"))

            if old_content.keys() != new_content.keys():
                places.append((*endpoint, f"{part} content type"))

            for media_type in old_content.keys() & new_content.keys():
                schemas.other_changes = []
                old_flat, new_flat = schemas.flatten(
                    _as_dict(_as_dict(old_content[media_type]).get("schema")),
                    _as_dict(_as_dict(new_content[media_type]).get("schema")),
                )
                fields = schemas.other_changes
                if part != "request":
                    # A response field that may now be missing.
                    fields += [
                        name
                        for name in old_flat["required"]
                        if name not in new_flat["required"]
                        and name in new_flat["properties"]
                    ]
                places += [
                    (*endpoint, part + ("" if name == ROOT else f" {name}"))
                    for name in fields
                ]

    return sorted(set(places))


def find_unchecked(
    old_spec: dict[str, Any],
    new_spec: dict[str, Any],
    findings: list[dict[str, Any]],
    unreadable: list[str] = (),
) -> list[str]:
    """Return plain-language warnings about anything that was not checked."""
    warnings = []
    specs = (old_spec, new_spec)

    old_servers, new_servers = (
        sorted(host + path for host, path in get_servers(spec))
        for spec in specs
    )
    if old_servers != new_servers:
        warnings.append(
            "The server address changed from "
            f"{_shorten(old_servers) or 'none'} to "
            f"{_shorten(new_servers) or 'none'}. Check the base URL in your code."
        )

    if any("swagger" in spec for spec in specs):
        warnings.append(
            "Swagger 2.0 is not fully supported. Type and request body "
            "changes may be missed."
        )

    missing = sorted(
        ref
        for spec in specs
        for ref in find_refs(spec)
        if "$ref" in _as_dict(follow(spec, {"$ref": ref}))
    )
    if missing:
        warnings.append(
            "Some $ref definitions are in other files or missing, so they "
            f"were not checked: {_shorten(list(dict.fromkeys(missing)))}."
        )

    other_changes = _find_other_changes(old_spec, new_spec)
    used = [
        place
        for place in other_changes
        if match_changes_to_calls(
            [{"method": place[0], "path": place[1]}],
            findings,
            get_servers(old_spec) | get_servers(new_spec),
        )[0]["affected_calls"]
    ]
    unused = [place for place in other_changes if place not in used]
    reason = (
        "changed in a way ChangePilot does not explain, such as allowed "
        "values, formats, limits or alternatives"
    )
    if used:
        # These matter most, so list every one of them.
        warnings.append(
            f"YOUR CODE calls endpoints where {len(used)} place(s) {reason}: "
            + ", ".join(" ".join(place) for place in used)
            + "."
        )
    if unused:
        warnings.append(
            f"{len(unused)} place(s) your code does not seem to call {reason}: "
            + _shorten([" ".join(place) for place in unused])
            + "."
        )

    if any(
        "security" in part
        for part in (
            *specs,
            *get_operations(old_spec).values(),
            *get_operations(new_spec).values(),
        )
    ):
        warnings.append("Login and security changes were not checked.")

    if unreadable:
        warnings.append(
            f"{len(unreadable)} Python file(s) could not be read: "
            f"{_shorten(list(unreadable))}."
        )

    unresolved = [
        f"{item['file']}:{item['line']}"
        for item in findings
        if item.get("url") is None
        and item.get("url_pattern") is None
        and any(
            word in item.get("call", "").lower()
            for word in HTTP_CLIENT_WORDS
        )
    ]
    if unresolved:
        warnings.append(
            f"{len(unresolved)} HTTP call(s) could not be matched because "
            "the URL is built while the code runs: "
            f"{_shorten(unresolved)}."
        )

    return warnings
