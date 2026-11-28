"""SBOM and manifests (BE-08)."""

from typing import Literal

from pydantic import Field

from app.domain.models.common import Model, NonEmptyStr

Ecosystem = Literal["npm", "maven", "gradle", "pypi", "go", "cargo", "nuget", "composer", "rubygems", "other"]


class Package(Model):
    ecosystem: Ecosystem
    name: NonEmptyStr
    version: str | None = None
    direct: bool | None = None
    """``None`` = not determinable."""
    scope: str | None = None
    """E.g. ``runtime``, ``dev``, ``test``."""
    manifest_path: str | None = None
    manifest_line: int | None = Field(default=None, ge=1)
    purl: str | None = None
    licenses: tuple[str, ...] = ()


class DependencyInventory(Model):
    """Artifact ``deps.inventory`` (SBOM, syft)."""

    packages: tuple[Package, ...]
    tool: str = "syft"
    tool_version: str | None = None


class DeclaredDependency(Model):
    name: NonEmptyStr
    version_spec: str | None = None
    line: int = Field(ge=1)
    scope: str | None = None


class Manifest(Model):
    path: NonEmptyStr
    ecosystem: Ecosystem
    published_name: str | None = None
    """Maven ``groupId:artifactId``, npm name, Go module path, PyPI name."""
    declared: tuple[DeclaredDependency, ...] = ()


class ManifestIndex(Model):
    """Artifact ``deps.manifests`` (read purely syntactically)."""

    manifests: tuple[Manifest, ...]
