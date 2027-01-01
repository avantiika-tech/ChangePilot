"""Work out which values an HTTP call sends, without running the code.

Every answer is cautious: if the code does not prove that a value is sent or
left out, the call keeps being reported.
"""

import ast
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from app.url_resolver import UNKNOWN, UrlResolver

# Libraries whose module-level functions add no hidden parameters.
PLAIN_MODULES = {"requests", "httpx"}
VALUE_KEYWORDS = {"params", "headers", "json", "data"}
REQUEST_NAMES = {
    "get", "post", "put", "patch", "delete", "options", "head", "request",
}

NEEDS_VALUE = {
    "added_parameter",
    "parameter_became_required",
    "request_body_property_added",
    "request_body_property_became_required",
}
NEEDS_REMOVAL = {"removed_parameter", "request_body_property_removed"}


class Values:
    """The names a call sends in one place, such as its query string."""

    def __init__(self, complete: bool = True):
        self.sure: set[str] = set()
        self.possible: set[str] = set()
        self.complete = complete

    def add(self, name: str, is_sure: bool) -> None:
        self.possible.add(name)
        if is_sure:
            self.sure.add(name)
        else:
            self.sure.discard(name)


def _bindings(name: ast.Name, resolver: UrlResolver) -> list[ast.AST]:
    scope = resolver._scope(name)
    while name.id not in resolver.bindings.get(scope, {}):
        if scope not in resolver.parents:
            return []
        scope = resolver._scope(scope)
    return resolver.bindings[scope][name.id]


def _argument_may_be_none(argument: ast.arg, resolver: UrlResolver) -> bool:
    arguments = resolver.parents[argument][0]
    if not isinstance(arguments, ast.arguments):
        return True
    positional = arguments.posonlyargs + arguments.args
    defaults = dict(zip(reversed(positional), reversed(arguments.defaults)))
    defaults.update(zip(arguments.kwonlyargs, arguments.kw_defaults))

    hint = ast.unparse(argument.annotation) if argument.annotation else ""
    default = defaults.get(argument)
    return (
        "None" in hint
        or "Optional" in hint
        or (default is not None and _may_be_none(default, resolver))
    )


def _may_be_none(
    value: ast.AST,
    resolver: UrlResolver,
    seen: frozenset[str] = frozenset(),
) -> bool:
    """Return True if a value could be None, which requests does not send."""
    for node in ast.walk(value):
        if isinstance(node, ast.Constant) and node.value is None:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            # dict.get() and os.environ.get() return None if nothing is found.
            if node.func.attr in {"get", "getenv", "pop"}:
                return True

    if not isinstance(value, ast.Name) or value.id in seen:
        return False

    for target in _bindings(value, resolver):
        if isinstance(target, ast.arg):
            if _argument_may_be_none(target, resolver):
                return True
            continue
        assigned = getattr(resolver.parents[target][0], "value", None)
        if isinstance(assigned, ast.AST) and _may_be_none(
            assigned, resolver, seen | {value.id}
        ):
            return True
    return False


def _find_dictionary(
    node: ast.AST,
    call: ast.Call,
    resolver: UrlResolver,
) -> ast.AST | None:
    """Return the dictionary behind a value, if nothing can have changed it."""
    if not isinstance(node, ast.Name):
        return node

    scope = resolver._scope(call)
    targets = resolver.bindings.get(scope, {}).get(node.id, [])
    if len(targets) != 1 or isinstance(targets[0], ast.arg):
        return None

    statement = resolver._statement(targets[0])
    parent = resolver.parents[targets[0]][0]
    if (
        not isinstance(parent, (ast.Assign, ast.AnnAssign))
        or (isinstance(parent, ast.Assign) and len(parent.targets) != 1)
        or statement.lineno >= resolver._statement(call).lineno
        or resolver.parents.get(statement) not in resolver._blocks(call)
    ):
        return None

    # Any other use, such as params.pop("x") or change(params), may change it.
    for use in ast.walk(scope):
        if (
            isinstance(use, ast.Name)
            and use.id == node.id
            and use is not targets[0]
        ):
            keyword = resolver.parents[use][0]
            owner = resolver.parents[keyword][0]
            if not (
                isinstance(keyword, ast.keyword)
                and keyword.arg in VALUE_KEYWORDS
                and isinstance(owner, ast.Call)
                and isinstance(owner.func, ast.Attribute)
                and owner.func.attr in REQUEST_NAMES
            ):
                return None
    return parent.value


def _read_dictionary(
    node: ast.AST,
    call: ast.Call,
    resolver: UrlResolver,
) -> Values:
    """Read the names in {"a": 1} or dict(a=1)."""
    node = _find_dictionary(node, call, resolver)

    if isinstance(node, ast.Dict):
        pairs = list(zip(node.keys, node.values))
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "dict"
        and not node.args
    ):
        pairs = [
            (None if item.arg is None else ast.Constant(item.arg), item.value)
            for item in node.keywords
        ]
    else:
        return Values(complete=False)

    values = Values()
    for key, value in pairs:
        if isinstance(key, ast.Constant):
            if isinstance(key.value, str):
                values.add(key.value, not _may_be_none(value, resolver))
        else:
            # {**other} or {name: 1} can add anything or replace earlier names.
            values.complete = False
            values.sure.clear()
    return values


def _is_plain_module(call: ast.Call, tree: ast.AST, resolver: UrlResolver) -> bool:
    """Return True for requests.get(), where `requests` is the library."""
    owner = call.func.value if isinstance(call.func, ast.Attribute) else None
    if not isinstance(owner, ast.Name) or owner.id not in PLAIN_MODULES:
        return False
    if any(owner.id in names for names in resolver.bindings.values()):
        return False
    return any(
        isinstance(node, ast.Import)
        and any(
            alias.name == owner.id and alias.asname is None
            for alias in node.names
        )
        for node in ast.walk(tree)
    )


def find_sent_values(
    call: ast.Call,
    url_text: str,
    tree: ast.AST,
    resolver: UrlResolver,
) -> dict[str, Values]:
    """Return what a call sends in its query string, headers and body."""
    keywords = {item.arg: item.value for item in call.keywords}
    is_plain = _is_plain_module(call, tree, resolver)
    url_position = (
        1
        if isinstance(call.func, ast.Attribute) and call.func.attr == "request"
        else 0
    )
    everything_visible = (
        is_plain
        and None not in keywords
        and len(call.args) <= url_position + 1
        and not any(isinstance(item, ast.Starred) for item in call.args)
    )

    def read(keyword: str) -> Values:
        if keyword not in keywords:
            return Values()
        return _read_dictionary(keywords[keyword], call, resolver)

    query = read("params")
    # httpx drops the query string in the URL when `params` is also given.
    if "params" not in keywords or (is_plain and call.func.value.id == "requests"):
        for name, _ in parse_qsl(
            urlsplit(url_text).query, keep_blank_values=True
        ):
            if UNKNOWN not in name:
                query.add(name, True)
    path, _, in_url = url_text.partition("?")
    last_part = path.rsplit("/", 1)[-1]
    if UNKNOWN in in_url or (UNKNOWN in last_part and last_part != UNKNOWN):
        query.complete = False

    headers = Values(complete=False)
    for name in read("headers").sure:
        headers.add(name.lower(), True)

    if "json" in keywords and "data" in keywords:
        body = Values(complete=False)
    else:
        body = read("json" if "json" in keywords else "data")
    if {"content", "files"} & keywords.keys():
        body.complete = False

    for values in (query, body):
        values.complete = values.complete and everything_visible
    return {"query": query, "header": headers, "body": body}


def describe_handled(
    change: dict[str, Any],
    sent: dict[str, Values] | None,
) -> str | None:
    """Explain why a call already follows a change, or return None."""
    if not sent:
        return None

    evidence = change.get("evidence", {})
    if "property" in evidence:
        name, values = evidence["property"], sent["body"]
        # Nested names such as address.city are not checked.
        if not isinstance(name, str) or any(mark in name for mark in ".[{("):
            return None
    else:
        name = evidence.get("parameter")
        values = sent.get(evidence.get("in"))
    if not isinstance(name, str) or values is None:
        return None

    change_type = change.get("type")
    wanted = name.lower() if evidence.get("in") == "header" else name
    if (
        change_type in NEEDS_VALUE
        and change.get("breaking")
        and wanted in values.sure
    ):
        return f"already sends '{name}' - check that the value is right"
    if (
        change_type in NEEDS_REMOVAL
        and values.complete
        and wanted not in values.possible
    ):
        return f"does not send '{name}'"
    return None
