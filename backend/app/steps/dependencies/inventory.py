"""Run Syft on isolated manifests and normalize CycloneDX components."""

import json
import posixpath
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from app.domain.models.dependencies import (
    DeclaredDependency,
    DependencyInventory,
    Ecosystem,
    Manifest,
    Package,
)
from app.domain.models.inventory import FileInventory
from app.pipeline.context import StepContext
from app.ports.tools import ToolFailed, ToolInvocation, ToolName
from app.steps.dependencies.manifests import LOCKS, content, ecosystem_for, eligible, location, read_manifests

ECO_SYSTEM: dict[str, Ecosystem] = {
    "npm": "npm",
    "pypi": "pypi",
    "maven": "maven",
    "golang": "go",
    "cargo": "cargo",
    "nuget": "nuget",
    "composer": "composer",
    "gem": "rubygems",
}
IS_VERSION = re.compile(r"^v?\d+(?:\.\d+)*(?:[-+._][A-Za-z0-9.+_-]+)?$")
SYFT_ENV = {
    "SYFT_CHECK_FOR_APP_UPDATE": "false",
    "SYFT_LICENSE_CONTENT": "none",
    "SYFT_GOLANG_USE_PACKAGES_LIB": "false",
    "SYFT_GOLANG_SEARCH_LOCAL_MOD_CACHE_LICENSES": "false",
    "SYFT_GOLANG_SEARCH_LOCAL_VENDOR_LICENSES": "false",
    "SYFT_GOLANG_SEARCH_REMOTE_LICENSES": "false",
    "SYFT_JAVA_USE_NETWORK": "false",
    "SYFT_JAVASCRIPT_SEARCH_REMOTE_LICENSES": "false",
    "SYFT_PYTHON_SEARCH_REMOTE_LICENSES": "false",
}


def exact_version(text: str | None) -> str | None:
    version = (text or "").strip().removeprefix("==").strip()
    return version if IS_VERSION.fullmatch(version) else None


def normal_name(name: str, ecosystem: Ecosystem) -> str:
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", name).lower()
    return name.lower() if ecosystem in {"npm", "nuget"} else name


def components(cyclone: object) -> tuple[dict[str, Any], ...]:
    if isinstance(cyclone, dict):
        return tuple(item for item in cyclone.get("components", ()) if isinstance(item, dict))
    return ()


def licenses(component: dict[str, Any]) -> tuple[str, ...]:
    values = set()
    for entry in component.get("licenses", ()) or ():
        if not isinstance(entry, dict):
            continue
        value = entry.get("expression")
        if not isinstance(value, str):
            license_data = entry.get("license", {})
            if isinstance(license_data, dict):
                value = license_data.get("id") or license_data.get("name")
        if isinstance(value, str) and value:
            values.add(value)
    return tuple(sorted(values))


def source_path(component: dict[str, Any], paths: dict[str, str]) -> str | None:
    locations: set[str] = set()
    for prop in component.get("properties", ()) or ():
        if not isinstance(prop, dict) or not isinstance(prop.get("name"), str):
            continue
        if prop["name"].startswith("syft:location:") and prop["name"].endswith(":path"):
            value = prop.get("value")
            if isinstance(value, str):
                locations.add(value.lstrip("/"))
    return next((path for path in sorted(locations) if path in paths), None)


def identity(component: dict[str, Any]) -> tuple[Ecosystem, str, str | None] | None:
    purl = component.get("purl")
    if not isinstance(purl, str) or not purl.startswith("pkg:"):
        return None
    raw = purl.removeprefix("pkg:").split("?", 1)[0]
    tag, head, value = raw.partition("/")
    style = ECO_SYSTEM.get(tag)
    if not head or style is None:
        return None
    slug, _, _version = value.partition("@") if not value.startswith("@") else value.rpartition("@")
    if not slug:
        slug = value
    name = unquote(slug)
    if style == "maven":
        name = name.replace("/", ":", 1)
    version = component.get("version")
    return style, name, version if isinstance(version, str) and version else None


def match_declaration(
    style: Ecosystem,
    name: str,
    path: str | None,
    manifests: tuple[Manifest, ...],
) -> tuple[Manifest, DeclaredDependency] | None:
    viable = []
    for manifest in manifests:
        if manifest.ecosystem != style and not (style == "maven" and manifest.ecosystem == "gradle"):
            continue
        for item in manifest.declared:
            if normal_name(item.name, style) == normal_name(name, style) and item.scope != "indirect":
                same_directory = path is not None and posixpath.dirname(path) == posixpath.dirname(
                    manifest.path
                )
                viable.append((not same_directory, manifest.path, item.line, manifest, item))
    if not viable:
        return None
    _, _, _, manifest, item = min(viable, key=lambda match: match[:3])
    return manifest, item


def normalize(
    cyclone: object, paths: dict[str, str], manifests: tuple[Manifest, ...], version: str | None
) -> DependencyInventory:
    packages: dict[tuple[Ecosystem, str, str | None, str | None], Package] = {}
    found: set[tuple[str, str]] = set()
    for component in components(cyclone):
        info = identity(component)
        if info is None:
            continue
        style, name, package_version = info
        path = source_path(component, paths)
        declared = match_declaration(style, name, path, manifests)
        direct = None
        line = None
        scope = None
        if declared is not None:
            manifest, item = declared
            path, line, scope = manifest.path, item.line, item.scope
            direct = True
            found.add((path, item.name))
        elif path:
            line = location(paths[path], name.rsplit("/", 1)[-1].split(":")[-1])
            if any(
                posixpath.dirname(manifest.path) == posixpath.dirname(path) and manifest.ecosystem == style
                for manifest in manifests
            ):
                direct = False
        key = (style, name, package_version, path)
        existing = packages.get(key)
        tags = set(licenses(component)) | (set(existing.licenses) if existing else set())
        packages[key] = Package(
            ecosystem=style,
            name=name,
            version=package_version,
            direct=direct,
            scope=scope,
            manifest_path=path,
            manifest_line=line,
            purl=component["purl"],
            licenses=tuple(sorted(tags)),
        )
    for manifest in manifests:
        for item in manifest.declared:
            if (manifest.path, item.name) in found:
                continue
            style = manifest.ecosystem
            package_version = exact_version(item.version_spec)
            key = (style, item.name, package_version, manifest.path)
            packages[key] = Package(
                ecosystem=style,
                name=item.name,
                version=package_version,
                scope=item.scope,
                direct=item.scope != "indirect",
                manifest_path=manifest.path,
                manifest_line=item.line,
            )
    return DependencyInventory(
        packages=tuple(
            sorted(
                packages.values(),
                key=lambda item: (
                    item.ecosystem,
                    item.name,
                    item.version or "",
                    item.manifest_path or "",
                ),
            )
        ),
        tool_version=version,
        tool="syft" if version else "manifest",
    )


def make_inventory(ctx: StepContext, inventory: FileInventory) -> DependencyInventory:
    version = ctx.tools.version(ToolName.SYFT)
    manifests = read_manifests(ctx, inventory)
    if version is None:
        return normalize({}, {}, manifests.manifests, None)
    scratch = ctx.scratch / "manifests"
    scratch.mkdir(exist_ok=True)
    paths: dict[str, str] = {}
    for item in inventory.files:
        if not eligible(item) or not (ecosystem_for(item.path) or Path(item.path).name.lower() in LOCKS):
            continue
        blob = content(ctx, item)
        path = scratch / item.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        paths[item.path] = blob.decode("utf-8-sig", errors="replace")
    cyclone = {}
    if paths:
        response = ctx.tools.run(
            ToolInvocation(
                tool=ToolName.SYFT,
                args=("scan", "dir:manifests", "-o", "cyclonedx-json"),
                cwd=ctx.scratch,
                timeout_s=180,
                extra_env=SYFT_ENV,
                max_output_bytes=64 * 1024 * 1024,
            )
        )
        if response.exit_code != 0:
            raise ToolFailed(ToolName.SYFT, response.exit_code, b"Syft scan failed")
        cyclone = json.loads(response.stdout)
    return normalize(cyclone, paths, manifests.manifests, version)
