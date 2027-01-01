"""Read API server addresses from a spec and check request URLs against them."""

import re
from typing import Any
from urllib.parse import urlparse


def get_servers(spec: dict[str, Any]) -> set[tuple[str, str]]:
    """Return the (host, base path) of every server listed in a spec."""
    addresses = []

    servers = spec.get("servers")
    for server in servers if isinstance(servers, list) else []:
        if isinstance(server, dict) and isinstance(server.get("url"), str):
            addresses.append(server["url"])

    # Swagger 2.0 keeps the host and base path in separate fields.
    if "host" in spec or "basePath" in spec:
        addresses.append(f"//{spec.get('host', '')}{spec.get('basePath', '')}")

    found = set()
    for address in addresses:
        parsed = urlparse(address)
        found.add((parsed.netloc.lower(), parsed.path.rstrip("/")))
    return found


def make_path_regex(path: str) -> str:
    """Turn a path such as /users/{id} into a regular expression."""
    return re.sub(r"\\\{[^/]+?\\\}", r"[^/]+", re.escape(path))


def make_base_path_regex(servers: set[tuple[str, str]]) -> str:
    """Return a regular expression for an optional base path such as /v1."""
    paths = sorted({make_path_regex(path) for _, path in servers if path})
    return f"(?:{'|'.join(paths)})?" if paths else ""


def is_other_host(host: str, servers: set[tuple[str, str]]) -> bool:
    """Return True if a known request host is not one the spec lists."""
    hosts = [server for server, _ in servers if server]
    if not hosts or not host or "{" in host or host == "unknown-host":
        return False
    return not any(
        re.fullmatch(make_path_regex(known), host.lower()) for known in hosts
    )
