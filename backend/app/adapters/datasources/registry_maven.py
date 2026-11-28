"""Public Maven Central artifact release metadata."""

import re
from xml.etree import ElementTree as ET

from app.adapters.datasources.registry_http import PackageRegistry
from app.contracts.plugins import DataSource


def resource(package: str) -> str:
    group, artifact = package.split(":")
    return f"/maven2/{group.replace('.', '/')}/{artifact}/maven-metadata.xml"


def parse(content: bytes) -> dict[str, object]:
    decoded = content.decode("utf-8")
    if re.search(r"<!DOCTYPE|<!ENTITY", decoded, re.IGNORECASE):
        raise ValueError("DTD in Maven metadata")
    root = ET.fromstring(decoded)  # noqa: S314 - DTDs excluded before parsing
    return {"latest": root.findtext("versioning/release") or root.findtext("versioning/latest")}


SOURCES: tuple[DataSource, ...] = (
    PackageRegistry(
        "registry-maven",
        "https://repo.maven.apache.org",
        r"[A-Za-z0-9][A-Za-z0-9_.-]*:[A-Za-z0-9][A-Za-z0-9_.-]*",
        resource,
        parse,
    ),
)
