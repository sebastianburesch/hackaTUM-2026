"""Public Go module proxy metadata."""

import json
from urllib.parse import quote

from app.adapters.datasources.registry_http import PackageRegistry
from app.contracts.plugins import DataSource


def resource(path: str) -> str:
    escaped = "".join("!" + c.lower() if c.isupper() else c for c in path)
    return "/" + quote(escaped, safe="/!") + "/@latest"


def parse(content: bytes) -> dict[str, object]:
    return {"latest": json.loads(content).get("Version")}


SOURCES: tuple[DataSource, ...] = (
    PackageRegistry(
        "registry-go", "https://proxy.golang.org", r"[A-Za-z0-9.-]+(?:/[A-Za-z0-9_.-]+)+", resource, parse
    ),
)
