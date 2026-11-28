"""Public npm latest-release metadata."""

import json
from urllib.parse import quote

from app.adapters.datasources.registry_http import PackageRegistry
from app.contracts.plugins import DataSource


def parse(content: bytes) -> dict[str, object]:
    info = json.loads(content)
    return {"latest": info.get("version"), "deprecated": bool(info.get("deprecated"))}


SOURCES: tuple[DataSource, ...] = (
    PackageRegistry(
        "registry-npm",
        "https://registry.npmjs.org",
        r"(?:@[a-z0-9._-]+/)?[a-z0-9._-]+",
        lambda package: "/" + quote(package, safe="") + "/latest",
        parse,
    ),
)
