"""Public PyPI project metadata."""

import json
from urllib.parse import quote

from app.adapters.datasources.registry_http import PackageRegistry
from app.contracts.plugins import DataSource


def parse(content: bytes) -> dict[str, object]:
    info = json.loads(content).get("info", {})
    return {"latest": info.get("version")}


SOURCES: tuple[DataSource, ...] = (
    PackageRegistry(
        "registry-pypi",
        "https://pypi.org",
        r"[A-Za-z0-9][A-Za-z0-9._-]*",
        lambda package: "/pypi/" + quote(package, safe="") + "/json",
        parse,
    ),
)
