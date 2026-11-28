"""Extension points (Abschnitt 13): language plugins, import resolvers, data sources, renderers."""

import fnmatch
import posixpath
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel

from app.domain.models.common import CodeSpan, Layer, LineSpan, Tier
from app.domain.models.comparison import Comparison
from app.domain.models.parse import ResolutionStatus, ResolvedImport
from app.domain.models.report import Report
from app.domain.models.syntax import SyntaxFile
from app.domain.models.views import SnippetView

__all__ = [
    "CONFIG_FILE_PATTERNS",
    "BaseLanguagePlugin",
    "DataSource",
    "ImportResolver",
    "LanguagePlugin",
    "RenderAssets",
    "RenderResult",
    "Renderer",
    "RepoIndex",
    "ResolutionStatus",
    "ResolvedImport",
]

CONFIG_FILE_PATTERNS: tuple[str, ...] = (
    "tsconfig*.json",
    "jsconfig*.json",
    "package.json",
    "angular.json",
    "nx.json",
    "lerna.json",
    "pnpm-workspace.yaml",
    "go.mod",
    "go.work",
    "pyproject.toml",
    "setup.cfg",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "Cargo.toml",
    "composer.json",
    "*.csproj",
)
"""Files ``RepoIndex.read_text`` may return (Abschnitt 13.3). Read purely as text, never evaluated."""


def _is_config_file(path: str) -> bool:
    name = posixpath.basename(path)
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in CONFIG_FILE_PATTERNS)


class RepoIndex:
    """Read-only view of one snapshot for import resolvers (Abschnitt 13.3).

    Offers all paths, paths per language, configuration files as text, the parsed ``SyntaxFile``s and a
    shared FQN index that plugins may fill (e.g. Java and Kotlin share the group ``jvm``).
    """

    def __init__(
        self,
        *,
        commit_sha: str,
        paths: Iterable[str],
        languages: Mapping[str, str],
        config_texts: Mapping[str, str],
        syntax: Mapping[str, SyntaxFile],
        repo_key: str = "",
    ) -> None:
        self.commit_sha = commit_sha
        self.repo_key = repo_key
        self._paths = tuple(sorted(set(paths)))
        self._path_set = frozenset(self._paths)
        self._languages = dict(languages)
        self._config = {p: t for p, t in config_texts.items() if _is_config_file(p)}
        self._syntax = dict(syntax)
        self._dirs = frozenset(self._ancestor_dirs())
        self._fqn: dict[str, dict[str, list[str]]] = {}

    def _ancestor_dirs(self) -> Iterable[str]:
        for path in self._paths:
            parent = posixpath.dirname(path)
            while parent:
                yield parent
                parent = posixpath.dirname(parent)

    # --- paths ------------------------------------------------------------------------------------------
    @property
    def paths(self) -> tuple[str, ...]:
        return self._paths

    def exists(self, path: str) -> bool:
        return path in self._path_set

    def is_dir(self, path: str) -> bool:
        return path.strip("/") in self._dirs

    def files_in_dir(self, directory: str) -> tuple[str, ...]:
        prefix = directory.strip("/") + "/" if directory.strip("/") else ""
        return tuple(p for p in self._paths if p.startswith(prefix) and "/" not in p[len(prefix) :])

    def paths_for_language(self, language: str) -> tuple[str, ...]:
        return tuple(p for p in self._paths if self._languages.get(p) == language)

    def language_of(self, path: str) -> str | None:
        return self._languages.get(path)

    def resolve_with_extensions(
        self, base: str, extensions: Iterable[str], index_names: Iterable[str] = ()
    ) -> str | None:
        """First existing of ``base``, ``base + ext`` and ``base/<index_name>``; ``base`` is normalized."""
        normalized = posixpath.normpath(base).lstrip("/")
        if normalized.startswith(".."):
            return None
        if self.exists(normalized):
            return normalized
        exts = tuple(extensions)
        for ext in exts:
            if self.exists(normalized + ext):
                return normalized + ext
        for index_name in index_names:
            candidate = f"{normalized}/{index_name}" if normalized not in ("", ".") else index_name
            if self.exists(candidate):
                return candidate
        return None

    # --- content ----------------------------------------------------------------------------------------
    def read_text(self, path: str) -> str | None:
        """Only configuration files (``CONFIG_FILE_PATTERNS``); anything else raises ``PermissionError``."""
        if not _is_config_file(path):
            raise PermissionError(f"RepoIndex.read_text only serves configuration files, not {path!r}")
        return self._config.get(path)

    def config_files(self, name_pattern: str) -> tuple[str, ...]:
        return tuple(
            sorted(p for p in self._config if fnmatch.fnmatchcase(posixpath.basename(p), name_pattern))
        )

    def syntax_file(self, path: str) -> SyntaxFile | None:
        return self._syntax.get(path)

    def syntax_files(self, language: str | None = None) -> tuple[SyntaxFile, ...]:
        files = (self._syntax[p] for p in sorted(self._syntax))
        return tuple(f for f in files if language is None or f.language == language)

    # --- FQN index (filled by plugins) --------------------------------------------------------------------
    def register_fqn(self, group: str, fqn: str, path: str) -> None:
        entries = self._fqn.setdefault(group, {}).setdefault(fqn, [])
        if path not in entries:
            entries.append(path)
            entries.sort()

    def lookup_fqn(self, group: str, fqn: str) -> tuple[str, ...]:
        return tuple(self._fqn.get(group, {}).get(fqn, ()))

    def has_fqn_group(self, group: str) -> bool:
        return group in self._fqn

    # --- helpers ------------------------------------------------------------------------------------------
    def span(self, path: str, line_span: LineSpan) -> CodeSpan:
        return CodeSpan.at(path, line_span, self.commit_sha, self.repo_key)


@runtime_checkable
class ImportResolver(Protocol):
    def resolve(self, file: SyntaxFile) -> Iterable[ResolvedImport]: ...


@runtime_checkable
class LanguagePlugin(Protocol):
    """Language plugin (Abschnitt 13.2). ``parse`` must be pure (bytes in, model out) so that results can be
    cached per blob and parsed in ``parse_blobs`` fan-out jobs."""

    id: str
    display: str
    version: str
    """Bump when the extraction changes → invalidates the blob cache."""
    grammar_version: str
    """Pinned tree-sitter grammar (empty for broad plugins)."""
    tier: Tier
    extensions: frozenset[str]
    separator: str

    def handles(self, path: str) -> bool: ...

    def parse_variant(self, path: str) -> str:
        """Path-dependent parse mode that is part of the blob-cache key (e.g. ``tsx`` vs ``ts``, ``d.ts``).
        Return ``""`` when parsing depends on the bytes only."""
        ...

    def parse(self, path: str, source: bytes) -> SyntaxFile: ...

    def module_key(self, path: str, parsed: SyntaxFile) -> tuple[str, ...] | None: ...

    def resolver(self, index: RepoIndex) -> ImportResolver: ...

    def layer_hint(self, path: str, parsed: SyntaxFile) -> Layer | None: ...

    def source_roots(self, index: RepoIndex) -> tuple[str, ...]: ...

    def test_framework(self, parsed: SyntaxFile) -> str | None: ...


class _NoImports:
    def resolve(self, file: SyntaxFile) -> Iterable[ResolvedImport]:
        return ()


class BaseLanguagePlugin:
    """Convenience base with sensible defaults. Plugins override what they support."""

    id: str = ""
    display: str = ""
    version: str = "0"
    grammar_version: str = ""
    tier: Tier = Tier.BROAD
    extensions: frozenset[str] = frozenset()
    separator: str = "/"

    def handles(self, path: str) -> bool:
        name = posixpath.basename(path).lower()
        return any(name.endswith(ext) for ext in self.extensions)

    def parse_variant(self, path: str) -> str:
        return ""

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        raise NotImplementedError(f"{type(self).__name__}.parse")

    def module_key(self, path: str, parsed: SyntaxFile) -> tuple[str, ...] | None:
        directory = posixpath.dirname(path)
        return tuple(directory.split("/")) if directory else None

    def resolver(self, index: RepoIndex) -> ImportResolver:
        return _NoImports()

    def layer_hint(self, path: str, parsed: SyntaxFile) -> Layer | None:
        return None

    def source_roots(self, index: RepoIndex) -> tuple[str, ...]:
        return ()

    def test_framework(self, parsed: SyntaxFile) -> str | None:
        return None


@runtime_checkable
class DataSource(Protocol):
    """External data (OSV, EPSS, KEV, Codecov, registries). Read-only, with timeout, sends only public
    package names / CVE IDs (Abschnitt 13.4). Accessed through ``ctx.data`` which snapshots responses."""

    id: str

    def fetch(self, query: BaseModel) -> bytes: ...


RenderType = Literal["pptx", "sarif", "report_html", "report_pdf", "report_md"]


@dataclass(frozen=True)
class RenderAssets:
    theme: Mapping[str, object]
    """Content of ``packages/design-tokens/dist/pptx-theme.json``."""
    images: Mapping[str, bytes] = field(default_factory=dict)
    snippets: tuple[SnippetView, ...] = ()
    locale: str = "de"


@dataclass(frozen=True)
class RenderResult:
    path: Path
    media_type: str
    size_bytes: int


@runtime_checkable
class Renderer(Protocol):
    """Renderers never access the database (Abschnitt 13.7)."""

    type: RenderType

    def render(self, model: Report | Comparison, assets: RenderAssets, out: Path) -> RenderResult: ...
