"""Work out request URLs from Python code without running it."""

import ast
import re


# Stands for any part of a URL that is only known while the code runs.
UNKNOWN = "{*}"

SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


class UrlResolver:
    """Resolve strings in one file, respecting functions and branches."""

    def __init__(self, tree: ast.AST):
        self.parents: dict[ast.AST, tuple[ast.AST, str]] = {}
        self.bindings: dict[ast.AST, dict[str, list[ast.AST]]] = {}

        for parent in ast.walk(tree):
            for field, value in ast.iter_fields(parent):
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        self.parents[child] = (parent, field)

        for node in ast.walk(tree):
            if isinstance(node, ast.arg):
                self._bind(node.arg, node)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                self._bind(node.id, node)

    def _bind(self, name: str, node: ast.AST) -> None:
        names = self.bindings.setdefault(self._scope(node), {})
        names.setdefault(name, []).append(node)

    def _scope(self, node: ast.AST) -> ast.AST:
        while node in self.parents:
            node = self.parents[node][0]
            if isinstance(node, SCOPES):
                break
        return node

    def _statement(self, node: ast.AST) -> ast.AST:
        while node in self.parents and not isinstance(node, ast.stmt):
            node = self.parents[node][0]
        return node

    def _blocks(self, node: ast.AST) -> set[tuple[ast.AST, str]]:
        """Return every code block that contains this node."""
        blocks = set()
        while node in self.parents:
            if isinstance(node, ast.stmt):
                blocks.add(self.parents[node])
            node = self.parents[node][0]
        return blocks

    def _resolve_name(self, name: str, site: ast.AST) -> str:
        scope = self._scope(site)
        line = self._statement(site).lineno
        blocks = self._blocks(site)

        while True:
            found = [
                node
                for node in self.bindings.get(scope, {}).get(name, [])
                if isinstance(node, ast.arg)
                or line is None
                or self._statement(node).lineno < line
            ]
            if found:
                break
            if scope not in self.parents:
                return UNKNOWN
            # Look in the surrounding function or file. It may run later,
            # so line order no longer matters there.
            scope, line = self._scope(scope), None

        last = max(
            found,
            key=lambda node: (not isinstance(node, ast.arg), node.lineno),
        )
        if isinstance(last, ast.arg):
            return UNKNOWN

        # Several values set in different branches: do not guess.
        statement = self._statement(last)
        if len(found) > 1 and self.parents.get(statement) not in blocks:
            return UNKNOWN

        parent = self.parents[last][0]
        if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value:
            return self.resolve(parent.value)
        if isinstance(parent, ast.AugAssign) and isinstance(parent.op, ast.Add):
            return self._resolve_name(name, parent) + self.resolve(parent.value)
        return UNKNOWN

    def is_decorator(self, node: ast.AST) -> bool:
        """Return True for calls such as @app.get("/users")."""
        return self.parents.get(node, (None, ""))[1] == "decorator_list"

    def holds_data(self, node: ast.AST) -> bool:
        """Return True if a value is clearly a dictionary, not a client."""
        if isinstance(node, (ast.Dict, ast.DictComp)):
            return True
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                return node.func.id == "dict"
            return isinstance(node.func, ast.Attribute) and (
                node.func.attr == "json"
            )
        if not isinstance(node, ast.Name):
            return False

        scope = self._scope(node)
        while node.id not in self.bindings.get(scope, {}):
            if scope not in self.parents:
                return False
            scope = self._scope(scope)

        # Every value the name can have must be a dictionary.
        for target in self.bindings[scope][node.id]:
            parent = self.parents[target][0]
            value = getattr(parent, "value", None)
            if (
                not isinstance(parent, (ast.Assign, ast.AnnAssign))
                or value is None
                or isinstance(value, ast.Name)
                or not self.holds_data(value)
            ):
                return False
        return True

    def resolve(self, node: ast.AST) -> str:
        """Return the string, with UNKNOWN for parts that are not fixed."""
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else UNKNOWN

        if isinstance(node, ast.Name):
            return self._resolve_name(node.id, node)

        if isinstance(node, ast.JoinedStr):
            return "".join(self.resolve(part) for part in node.values)

        if isinstance(node, ast.FormattedValue):
            return self.resolve(node.value)

        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.resolve(node.left) + self.resolve(node.right)

        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            return re.sub(r"%[sdr]", lambda _: UNKNOWN, self.resolve(node.left))

        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format"
        ):
            text = self.resolve(node.func.value)
            return re.sub(r"\{[^{}]*\}", lambda _: UNKNOWN, text)

        return UNKNOWN


def make_url_pattern(text: str) -> str | None:
    """Turn a partly known URL into a pattern, or None if too little is known."""
    while UNKNOWN * 2 in text:
        text = text.replace(UNKNOWN * 2, UNKNOWN)

    if text.startswith(UNKNOWN + "://"):
        text = "https" + text[len(UNKNOWN):]
    elif text.startswith(UNKNOWN):
        rest = text[len(UNKNOWN):]
        separator = "" if rest[:1] in ("/", ".", ":") else "/"
        text = "https://unknown-host" + separator + rest

    path = text.split("://", 1)[-1].partition("/")[2]
    path = re.split(r"[?#]", path)[0]
    has_fixed_part = any(
        part and UNKNOWN not in part for part in path.split("/")
    )
    return text if has_fixed_part else None