"""Follow $ref pointers and flatten nested schemas so they can be compared."""

from collections import deque
from typing import Any
from urllib.parse import unquote


ROOT = "(body)"

# Keys that hold a collection of named items rather than schema keywords.
NAMED = {"properties", "patternProperties", "$defs", "definitions"}

# Keys that only describe a schema and never change how it behaves.
DOCS = {"description", "title", "example", "examples", "externalDocs"}

# Keys that are compared elsewhere, so they are not "other" details.
COMPARED = {
    "type", "properties", "required", "items",
    "additionalProperties", "allOf", "$ref",
}


def follow(spec: dict[str, Any], node: Any) -> Any:
    """Follow $ref pointers inside one spec. Unknown pointers are kept."""
    seen = set()

    while isinstance(node, dict) and isinstance(node.get("$ref"), str):
        pointer = node["$ref"]
        if pointer in seen or not pointer.startswith("#/"):
            return node
        seen.add(pointer)

        target: Any = spec
        for part in pointer[2:].split("/"):
            part = unquote(part).replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or part not in target:
                return node
            target = target[part]
        node = target

    return node


def resolve_parameters(spec: dict[str, Any], parameters: Any) -> list[Any]:
    """Return parameters with their own and their schema's $ref followed."""
    if not isinstance(parameters, list):
        return []

    resolved = []
    for parameter in parameters:
        parameter = follow(spec, parameter)
        if isinstance(parameter, dict) and "schema" in parameter:
            schema = follow(spec, parameter["schema"])
            parameter = {**parameter, "schema": schema}
        resolved.append(parameter)
    return resolved


def resolve_operation(
    spec: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, Any]:
    """Return an operation with its parameters, body and responses resolved."""
    resolved = dict(operation)

    if "parameters" in resolved:
        resolved["parameters"] = resolve_parameters(
            spec, resolved["parameters"]
        )
    if "requestBody" in resolved:
        resolved["requestBody"] = follow(spec, resolved["requestBody"])
    if isinstance(resolved.get("responses"), dict):
        resolved["responses"] = {
            # YAML reads 200 as a number and "200" as text.
            str(status): follow(spec, response)
            for status, response in resolved["responses"].items()
        }
    return resolved


def find_refs(node: Any) -> set[str]:
    """Return every $ref pointer used inside a value."""
    refs = set()
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if isinstance(item.get("$ref"), str):
                refs.add(item["$ref"])
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return refs


def _without_docs(node: Any, named: bool = False) -> Any:
    """Remove descriptions and examples, which do not affect behaviour."""
    if isinstance(node, list):
        return [_without_docs(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {
        key: _without_docs(value, not named and key in NAMED)
        for key, value in node.items()
        if named or not (key in DOCS or str(key).startswith("x-"))
    }


def _ref_pair(old: Any, new: Any) -> tuple[Any, Any] | None:
    """Return both $ref pointers, or None if neither schema uses one."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return None
    refs = (old.get("$ref"), new.get("$ref"))
    return None if refs == (None, None) else refs


class SchemaPair:
    """Compare schemas that belong to an old and a new spec."""

    def __init__(self, old_spec: dict[str, Any], new_spec: dict[str, Any]):
        self.old_spec = old_spec
        self.new_spec = new_spec
        self.changed_refs = self._find_changed_refs()
        self._levels: dict[tuple, dict[str, Any]] = {}
        self._flattened: dict[tuple, tuple] = {}
        # Fields with changes that ChangePilot does not compare in detail.
        self.other_changes: list[str] = []

    def _find_changed_refs(self) -> set[str]:
        uses = {}
        changed = set()

        for ref in find_refs(self.old_spec) | find_refs(self.new_spec):
            pointer = {"$ref": ref}
            old = follow(self.old_spec, pointer)
            new = follow(self.new_spec, pointer)
            uses[ref] = find_refs(old) | find_refs(new)
            if _without_docs(old) != _without_docs(new):
                changed.add(ref)

        # A definition also changes when something it points to changes.
        growing = True
        while growing:
            affected = {
                ref
                for ref, used in uses.items()
                if ref not in changed and used & changed
            }
            changed |= affected
            growing = bool(affected)

        return changed

    def same(self, old: Any, new: Any) -> bool:
        """Return True if two values behave the same, including their $refs."""
        return _without_docs(old) == _without_docs(new) and not (
            find_refs(old) & self.changed_refs
        )

    def _open(self, spec: dict[str, Any], schema: Any, depth: int = 0) -> dict:
        """Follow $ref, merge allOf and fill in a missing type."""
        schema = follow(spec, schema)
        if not isinstance(schema, dict):
            return {}

        parts = schema.get("allOf")
        if isinstance(parts, list) and depth < 20:
            merged = {key: schema[key] for key in schema if key != "allOf"}
            properties = {}
            required = []
            for part in [self._open(spec, item, depth + 1) for item in parts] + [
                {key: merged.get(key) for key in ("properties", "required")}
            ]:
                if isinstance(part.get("properties"), dict):
                    properties.update(part["properties"])
                if isinstance(part.get("required"), list):
                    required.extend(part["required"])
                merged = {**part, **merged}
            if properties:
                merged["properties"] = properties
            if required:
                merged["required"] = required
            schema = merged

        if "type" not in schema:
            if isinstance(schema.get("properties"), dict):
                schema = {**schema, "type": "object"}
            elif "items" in schema:
                schema = {**schema, "type": "array"}
        return schema

    def _compare_level(self, old: Any, new: Any) -> dict[str, Any]:
        """Compare one level of two schemas and list the parts below it."""
        key = (id(old), id(new))
        if key in self._levels:
            return self._levels[key]

        old_open = self._open(self.old_spec, old)
        new_open = self._open(self.new_spec, new)
        level = {
            # Keeping both schemas here keeps their ids valid.
            "source": (old, new),
            "old": old_open,
            "new": new_open,
            "old_only": {},
            "new_only": {},
            "old_required": [],
            "new_required": [],
            "below": [],
            "other": [] if self._same_details(old_open, new_open) else [""],
        }
        self._levels[key] = level

        # When the type itself changed, its fields cannot be compared.
        old_type, new_type = old_open.get("type"), new_open.get("type")
        level["type_changed"] = bool(
            old_type and new_type and old_type != new_type
        )
        if level["type_changed"]:
            return level

        old_required, new_required = (
            set(side["required"])
            if isinstance(side.get("required"), list)
            else set()
            for side in (old_open, new_open)
        )
        level["old_required"] = sorted(old_required - new_required)
        level["new_required"] = sorted(new_required - old_required)

        old_fields = old_open.get("properties")
        new_fields = new_open.get("properties")
        old_fields = old_fields if isinstance(old_fields, dict) else {}
        new_fields = new_fields if isinstance(new_fields, dict) else {}

        for field, old_field in old_fields.items():
            if field not in new_fields:
                level["old_only"]["." + field] = old_field
            elif not self.same(old_field, new_fields[field]):
                level["below"].append(
                    ("." + field, old_field, new_fields[field])
                )
        for field, new_field in new_fields.items():
            if field not in old_fields:
                level["new_only"]["." + field] = new_field

        for key, suffix in (("items", "[]"), ("additionalProperties", "{}")):
            old_item, new_item = old_open.get(key), new_open.get(key)
            if self.same(old_item, new_item):
                continue
            if isinstance(old_item, dict) and isinstance(new_item, dict):
                level["below"].append((suffix, old_item, new_item))
            else:
                level["other"].append(suffix)

        return level

    def flatten(
        self,
        old_schema: Any,
        new_schema: Any,
        old_required: bool = False,
        new_required: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        Return both schemas as flat objects that list every nested field.

        Nested fields are named like `address.city`, and list items like
        `tags[]`. Parts that did not change are left out. A definition used
        several times is reported at the first place it appears.
        """
        # Many endpoints share a schema, so each pair is worked out once.
        pair = _ref_pair(old_schema, new_schema)
        if pair is None:
            pair = (id(old_schema), id(new_schema))
        if pair not in self._flattened:
            self._flattened[pair] = self._flatten(old_schema, new_schema)
        flat_old, flat_new, other_changes = self._flattened[pair]
        self.other_changes.extend(other_changes)

        if new_required is True and old_required is not True:
            flat_old = {
                **flat_old,
                "properties": {ROOT: {}, **flat_old["properties"]},
            }
            flat_new = {
                **flat_new,
                "properties": {ROOT: {}, **flat_new["properties"]},
                "required": [ROOT, *flat_new["required"]],
            }
        return flat_old, flat_new

    def _flatten(
        self,
        old_schema: Any,
        new_schema: Any,
    ) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
        """Do the work for `flatten`, one level at a time."""
        flat_old = {"type": "object", "properties": {}, "required": []}
        flat_new = {"type": "object", "properties": {}, "required": []}
        other_changes = []

        seen = set()
        todo = deque([("", old_schema, new_schema)])

        while todo:
            name, old, new = todo.popleft()
            level = self._compare_level(old, new)

            def full(suffix: str) -> str:
                return (name + suffix).removeprefix(".") or ROOT

            if level["type_changed"]:
                flat_old["properties"][full("")] = level["old"]
                flat_new["properties"][full("")] = level["new"]

            refs = _ref_pair(old, new)
            if refs is not None:
                if refs in seen:
                    continue
                seen.add(refs)

            other_changes.extend(full(item) for item in level["other"])

            for flat, side in ((flat_old, "old"), (flat_new, "new")):
                flat["required"].extend(
                    full(f".{item}") for item in level[side + "_required"]
                )
                for suffix, schema in level[side + "_only"].items():
                    flat["properties"][full(suffix)] = schema

            todo.extend(
                (name + suffix, old_part, new_part)
                for suffix, old_part, new_part in level["below"]
            )

        # A field whose only change is that it became required.
        for field in set(flat_new["required"]) - set(flat_old["required"]):
            if (
                field not in flat_old["properties"]
                and field not in flat_new["properties"]
            ):
                flat_old["properties"][field] = {}
                flat_new["properties"][field] = {}

        return flat_old, flat_new, other_changes

    def _same_details(self, old: dict[str, Any], new: dict[str, Any]) -> bool:
        """Compare everything except what the diff engine already reports."""
        old_rest, new_rest = (
            {key: side[key] for key in side if key not in COMPARED}
            for side in (old, new)
        )
        return self.same(old_rest, new_rest)
