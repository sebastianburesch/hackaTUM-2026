"""Syntactic dependency declarations with manifest locations."""

import configparser
import json
import posixpath
import re
import tomllib
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Any
from xml.etree import ElementTree as ET

from app.domain.models.dependencies import DeclaredDependency, Ecosystem, Manifest, ManifestIndex
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile
from app.pipeline.context import MAX_SOURCE_BYTES, StepContext

MANIFESTS: dict[str, Ecosystem] = {
    "package.json": "npm",
    "pom.xml": "maven",
    "build.gradle": "gradle",
    "build.gradle.kts": "gradle",
    "pyproject.toml": "pypi",
    "setup.cfg": "pypi",
    "pipfile": "pypi",
    "requirements.txt": "pypi",
    "go.mod": "go",
    "cargo.toml": "cargo",
    "composer.json": "composer",
}
LOCKS = frozenset(
    {
        "package-lock.json",
        "npm-shrinkwrap.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lock",
        "poetry.lock",
        "uv.lock",
        "pipfile.lock",
        "pdm.lock",
        "go.sum",
        "cargo.lock",
        "composer.lock",
        "gemfile.lock",
        "packages.lock.json",
        "gradle.lockfile",
    }
)
PY_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^]]*\])?\s*(.*)$")
GRADLE = re.compile(
    r"\b(implementation|api|runtimeOnly|compileOnly|testImplementation|testRuntimeOnly|classpath)"
    r"""\s*\(?\s*['"]([^:'"]+):([^:'"]+)(?::([^'"]+))?['"]"""
)


def ecosystem_for(path: str) -> Ecosystem | None:
    name = posixpath.basename(path).lower()
    if re.fullmatch(r"requirements[\w.-]*\.txt", name):
        return "pypi"
    return MANIFESTS.get(name)


def eligible(item: InventoryFile) -> bool:
    return (
        item.file_class not in {FileClass.VENDORED, FileClass.GENERATED, FileClass.BINARY}
        and not item.too_large
        and item.size <= MAX_SOURCE_BYTES
        and not ({"gitlink", "symlink"} & set(item.reasons))
        and not any(part in {"", ".", "..", ".git"} for part in item.path.split("/"))
        and "\\" not in item.path
    )


def content(ctx: StepContext, item: InventoryFile) -> bytes:
    return (
        ctx.git.read_blob(item.blob, MAX_SOURCE_BYTES)
        if ctx.git
        else ctx.read_source(item.path, MAX_SOURCE_BYTES)
    )


def dict_object(data: object) -> dict[str, Any]:
    return data if isinstance(data, dict) else {}


def location(text: str, name: str, prefix: str | None = None) -> int:
    after = 0
    if prefix:
        heading = re.search(prefix, text, re.MULTILINE)
        if heading:
            after = heading.end()
    result = re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w.-])", text[after:], re.IGNORECASE)
    return text.count("\n", 0, after + result.start()) + 1 if result else 1


def dep(name: str, version: str | None, line: int, scope: str | None = None) -> DeclaredDependency:
    return DeclaredDependency(name=name, version_spec=version, line=line, scope=scope)


def package_json(text: str, ecosystem: Ecosystem) -> tuple[str | None, list[DeclaredDependency]]:
    package = dict_object(json.loads(text))
    name = package.get("name")
    fields: tuple[tuple[str, str], ...]
    if ecosystem == "composer":
        fields = (("require", "runtime"), ("require-dev", "dev"))
    else:
        fields = (
            ("dependencies", "runtime"),
            ("devDependencies", "dev"),
            ("peerDependencies", "peer"),
            ("optionalDependencies", "optional"),
        )
    return name if isinstance(name, str) else None, [
        dep(key, version, location(text, key, rf'"{field}"\s*:'), scope)
        for field, scope in fields
        for key, version in dict_object(package.get(field)).items()
        if isinstance(key, str) and key and isinstance(version, str)
    ]


def maven(text: str) -> tuple[str | None, list[DeclaredDependency]]:
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.IGNORECASE):
        return None, []
    root = ET.fromstring(text)  # noqa: S314 - DTDs and entity declarations are excluded before parsing
    for item in root.iter():
        item.tag = item.tag.rsplit("}", 1)[-1]
    group = root.findtext("groupId") or root.findtext("parent/groupId")
    artifact = root.findtext("artifactId")
    prop_node = root.find("properties")
    props = {child.tag: child.text for child in prop_node} if prop_node is not None else {}
    dependencies = []
    for item in root.findall("./dependencies/dependency") + root.findall(
        "./profiles/profile/dependencies/dependency"
    ):
        owner, library = item.findtext("groupId"), item.findtext("artifactId")
        if not owner or not library:
            continue
        version = item.findtext("version")
        if version and (match := re.fullmatch(r"\$\{([^}]+)\}", version)):
            version = props.get(match[1], version)
        # Use the declaration line from the dependency section, even when artifactId repeats in project metadata.
        line = location(text, library, r"<dependencies\b[^>]*>")
        dependencies.append(dep(f"{owner}:{library}", version, line, item.findtext("scope") or "runtime"))
    return f"{group}:{artifact}" if group and artifact else None, dependencies


def python_requirement(raw: str, line: int, scope: str) -> DeclaredDependency | None:
    cleaned = raw.strip().split(" #", 1)[0]
    if not cleaned or cleaned.startswith(("#", "-", ".", "/")):
        return None
    specification = cleaned.split(";", 1)[0].strip()
    match = PY_NAME.fullmatch(specification)
    if not match:
        return None
    return dep(match[1], match[2] or None, line, scope)


def python_entries(text: str, declarations: object, scope: str) -> Iterable[DeclaredDependency]:
    if isinstance(declarations, list):
        for raw in declarations:
            if isinstance(raw, str) and (item := python_requirement(raw, location(text, raw), scope)):
                yield item
    if isinstance(declarations, dict):
        for name, version in declarations.items():
            if not isinstance(name, str) or name.lower() == "python":
                continue
            raw_version = version if isinstance(version, str) else dict_object(version).get("version")
            yield dep(
                name, raw_version if isinstance(raw_version, str) else None, location(text, name), scope
            )


def pypi(text: str, name: str) -> tuple[str | None, list[DeclaredDependency]]:
    requirements: list[DeclaredDependency] = []
    project_name = None
    if name.startswith("requirements"):
        for lineno, line in enumerate(text.splitlines(), start=1):
            if item := python_requirement(line, lineno, "runtime"):
                requirements.append(item)
    elif name == "setup.cfg":
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(text)
        project_name = config.get("metadata", "name", fallback=None)
        raw = config.get("options", "install_requires", fallback="")
        requirements.extend(python_entries(text, raw.splitlines(), "runtime"))
        if config.has_section("options.extras_require"):
            for group, extras in config.items("options.extras_require"):
                requirements.extend(python_entries(text, extras.splitlines(), group))
    else:
        data = tomllib.loads(text)
        project = dict_object(data.get("project"))
        poetry = dict_object(dict_object(data.get("tool")).get("poetry"))
        project_name = project.get("name") or poetry.get("name")
        requirements.extend(python_entries(text, project.get("dependencies"), "runtime"))
        requirements.extend(python_entries(text, poetry.get("dependencies"), "runtime"))
        for group, declared in dict_object(project.get("optional-dependencies")).items():
            requirements.extend(python_entries(text, declared, group))
        for section, scope in (("packages", "runtime"), ("dev-packages", "dev")):
            requirements.extend(python_entries(text, data.get(section), scope))
    return project_name if isinstance(project_name, str) else None, requirements


def go_mod(text: str) -> tuple[str | None, list[DeclaredDependency]]:
    project = None
    dependencies = []
    in_block = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        left, _, comment = line.partition("//")
        values = left.strip().split()
        if not values:
            continue
        if values[0] == "module" and len(values) > 1:
            project = values[1].strip('"')
        elif values == ["require", "("]:
            in_block = True
        elif values == [")"]:
            in_block = False
        else:
            candidate = values if in_block else values[1:] if values[0] == "require" else ()
            if len(candidate) >= 2:
                scope = "indirect" if "indirect" in comment else "runtime"
                dependencies.append(dep(candidate[0].strip('"'), candidate[1], lineno, scope))
    return project, dependencies


def cargo(text: str) -> tuple[str | None, list[DeclaredDependency]]:
    raw = tomllib.loads(text)
    name = dict_object(raw.get("package")).get("name")
    dependencies = []
    for key, scope in (
        ("dependencies", "runtime"),
        ("dev-dependencies", "dev"),
        ("build-dependencies", "build"),
    ):
        for pkg, declaration in dict_object(raw.get(key)).items():
            details = dict_object(declaration)
            actual = details.get("package", pkg)
            spec = declaration if isinstance(declaration, str) else details.get("version")
            if isinstance(actual, str) and actual:
                dependencies.append(
                    dep(actual, spec if isinstance(spec, str) else None, location(text, pkg), scope)
                )
    return name if isinstance(name, str) else None, dependencies


def parse_manifest(path: str, text: str) -> Manifest | None:
    ecosystem = ecosystem_for(path)
    if ecosystem is None:
        return None
    try:
        match ecosystem:
            case "npm" | "composer":
                published, dependencies = package_json(text, ecosystem)
            case "maven":
                published, dependencies = maven(text)
            case "gradle":
                published = None
                dependencies = [
                    dep(
                        f"{match[2]}:{match[3]}",
                        match[4],
                        text.count("\n", 0, match.start()) + 1,
                        "test" if match[1].startswith("test") else "runtime",
                    )
                    for match in GRADLE.finditer(text)
                ]
            case "pypi":
                published, dependencies = pypi(text, PurePosixPath(path).name.lower())
            case "go":
                published, dependencies = go_mod(text)
            case "cargo":
                published, dependencies = cargo(text)
            case _:
                return None
    except (ValueError, RecursionError, ET.ParseError, configparser.Error):
        return None
    entries = {(item.name, item.scope, item.version_spec): item for item in reversed(dependencies)}
    return Manifest(
        path=path,
        ecosystem=ecosystem,
        published_name=published,
        declared=tuple(sorted(entries.values(), key=lambda item: (item.line, item.name, item.scope or ""))),
    )


def read_manifests(ctx: StepContext, inventory: FileInventory) -> ManifestIndex:
    result = []
    for item in inventory.files:
        if eligible(item) and ecosystem_for(item.path):
            parsed = parse_manifest(item.path, content(ctx, item).decode("utf-8-sig", errors="replace"))
            if parsed is not None:
                result.append(parsed)
    return ManifestIndex(manifests=tuple(result))
