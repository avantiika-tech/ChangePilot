"""Find the parts of an analysis that ChangePilot could not check."""

from typing import Any


COMBINED_SCHEMAS = {"allOf", "oneOf", "anyOf"}
HTTP_CLIENT_WORDS = ("requests", "httpx", "aiohttp", "session", "client")


def _walk(node: Any):
    """Yield every dictionary inside a spec section."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _is_nested(schema: dict[str, Any]) -> bool:
    """Return True if a schema has details below its top-level properties."""
    if COMBINED_SCHEMAS & schema.keys() or "items" in schema:
        return True

    properties = schema.get("properties")
    return isinstance(properties, dict) and any(
        isinstance(value, dict) and "properties" in value
        for value in properties.values()
    )


def find_unchecked(
    old_spec: dict[str, Any],
    new_spec: dict[str, Any],
    findings: list[dict[str, Any]],
) -> list[str]:
    """Return plain-language warnings about anything that was not checked."""
    warnings = []
    specs = (old_spec, new_spec)
    sections = [part for spec in specs for part in _walk(spec["paths"])]

    if any("swagger" in spec for spec in specs):
        warnings.append(
            "Swagger 2.0 is not fully supported. Type and request body "
            "changes may be missed."
        )

    if any("$ref" in part for part in sections):
        warnings.append(
            "The specs use $ref. Changes inside referenced definitions "
            "were not checked."
        )

    if any(_is_nested(part) for part in sections):
        warnings.append(
            "The specs use nested, array or combined schemas. Changes "
            "inside them were not checked."
        )

    if any(
        "security" in part for part in (old_spec, new_spec, *sections)
    ):
        warnings.append("Login and security changes were not checked.")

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
        shown = ", ".join(unresolved[:5])
        extra = len(unresolved) - 5
        more = f" and {extra} more" if extra > 0 else ""
        warnings.append(
            f"{len(unresolved)} HTTP call(s) could not be matched because "
            f"the URL is built while the code runs: {shown}{more}."
        )

    return warnings