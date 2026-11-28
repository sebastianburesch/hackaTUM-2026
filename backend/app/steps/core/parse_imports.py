"""``parse.imports`` (Abschnitt 12.6, 13.3): call the ``ImportResolver`` of every plugin with a ``RepoIndex``,
merge the results into file edges and break the import coverage down by status, method and ``type_only``."""

import fnmatch
import posixpath
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import ClassVar

from pydantic import Field

from app.contracts.artifacts import Key
from app.contracts.plugins import CONFIG_FILE_PATTERNS, ImportResolver, RepoIndex
from app.contracts.stages import Scope, Stage
from app.contracts.steps import REPO_ONLY
from app.domain.models.common import CodeSpan
from app.domain.models.inventory import FileInventory
from app.domain.models.parse import (
    DependencyEdges,
    ExternalPackageUsage,
    ExternalUsage,
    ImportCoverage,
    ImportCoverageRow,
    ResolutionStatus,
    ResolvedImport,
    resolution_rate,
)
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.language import LanguageRegistry
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

MAX_CONFIG_BYTES = 1024 * 1024


class ParseImportsParams(StepParams):
    max_config_bytes: int = Field(default=MAX_CONFIG_BYTES, ge=1)


def _root_of(path: str) -> str:
    return path.split("/", 1)[0] if "/" in path else "."


def _is_config(path: str) -> bool:
    name = posixpath.basename(path)
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in CONFIG_FILE_PATTERNS)


@register_step
class ParseImportsStep(PipelineStep):
    id: ClassVar[str] = "parse.imports"
    module_id: ClassVar[str] = "backbone"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = (Key.SYNTAX_FILES, Key.INVENTORY_FILES)
    provides: ClassVar[tuple[str, ...]] = (Key.DEPS_INTERNAL, Key.DEPS_EXTERNAL_USAGE, Key.COVERAGE_IMPORTS)
    analysis_kinds: ClassVar[frozenset[str]] = REPO_ONLY
    Params = ParseImportsParams

    def _config_texts(self, ctx: StepContext, inventory: FileInventory, max_bytes: int) -> dict[str, str]:
        texts: dict[str, str] = {}
        if ctx.workdir is None:
            return texts
        for item in inventory.files:
            if not _is_config(item.path) or item.size > max_bytes:
                continue
            try:
                texts[item.path] = ctx.read_source(item.path, max_bytes).decode("utf-8", errors="replace")
            except (OSError, ValueError, PermissionError) as exc:
                ctx.log.warning("config_unreadable", path=item.path, error=type(exc).__name__)
        return texts

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ParseImportsParams)
        inventory = ctx.inputs.get(Key.INVENTORY_FILES, FileInventory)
        syntax = ctx.inputs.get(Key.SYNTAX_FILES, SyntaxIndex)
        index = RepoIndex(
            commit_sha=ctx.snapshot.sha,
            paths=(f.path for f in inventory.files),
            languages={f.path: f.language for f in inventory.files if f.language},
            config_texts=self._config_texts(ctx, inventory, params.max_config_bytes),
            syntax=syntax.by_path(),
        )
        # Two passes: all resolvers are constructed first (they may fill the shared FQN index), then used.
        resolvers: dict[str, ImportResolver] = {}
        for plugin in ctx.languages.plugins:
            if LanguageRegistry.has_resolver(plugin):
                resolvers[plugin.id] = plugin.resolver(index)

        resolved: list[ResolvedImport] = []
        for file in syntax.files:
            resolver = resolvers.get(file.plugin_id or "")
            if resolver is None:
                continue
            for item in resolver.resolve(file):
                if item.source != file.path:
                    raise ValueError(
                        f"resolver {file.plugin_id} returned an import of {item.source} for {file.path}"
                    )
                if item.target is not None and not (index.exists(item.target) or index.is_dir(item.target)):
                    raise ValueError(
                        f"resolver {file.plugin_id} resolved {file.path} to unknown {item.target}"
                    )
                resolved.append(
                    item if item.language else item.model_copy(update={"language": file.language})
                )

        def sort_key(item: ResolvedImport) -> tuple[str, int, str, str]:
            return (item.source, item.span.start_line, item.target or "", item.external or "")

        resolved.sort(key=sort_key)
        internal = tuple(r for r in resolved if r.status is ResolutionStatus.RESOLVED)

        usage: dict[tuple[str, str], list[ResolvedImport]] = defaultdict(list)
        for item in resolved:
            if item.status is ResolutionStatus.EXTERNAL and item.external:
                usage[(item.ecosystem or "unknown", item.external)].append(item)
        packages = tuple(
            ExternalPackageUsage(
                ecosystem=ecosystem,
                name=name,
                importers=_unique_spans(i.span for i in items),
                type_only_share=sum(1 for i in items if i.type_only) / len(items),
            )
            for (ecosystem, name), items in sorted(usage.items())
        )

        rows = self._coverage_rows(syntax, resolved)
        totals: dict[ResolutionStatus, int] = defaultdict(int)
        for row in rows:
            for status, count in row.status_counts.items():
                totals[status] += count
        coverage = ImportCoverage(
            rows=rows,
            resolution_rate=resolution_rate(dict(totals)),
            languages_without_resolver=tuple(
                sorted(
                    {
                        f.language
                        for f in syntax.files
                        if f.imports and (f.plugin_id is None or f.plugin_id not in resolvers)
                    }
                )
            ),
        )
        return StepResult(
            artifacts={
                Key.DEPS_INTERNAL: DependencyEdges(imports=internal),
                Key.DEPS_EXTERNAL_USAGE: ExternalUsage(packages=packages),
                Key.COVERAGE_IMPORTS: coverage,
            },
            message=f"imports={len(resolved)} resolved={len(internal)} resolvers={len(resolvers)}",
        )

    @staticmethod
    def _coverage_rows(syntax: SyntaxIndex, resolved: list[ResolvedImport]) -> tuple[ImportCoverageRow, ...]:
        by_file: dict[str, list[ResolvedImport]] = defaultdict(list)
        for item in resolved:
            by_file[item.source].append(item)
        groups: dict[tuple[str, str], _Coverage] = {}
        for file in syntax.files:
            if not file.imports and not file.omitted_imports and file.path not in by_file:
                continue
            group = groups.setdefault((file.language, _root_of(file.path)), _Coverage())
            for item in by_file.get(file.path, ()):
                group.status[item.status] += 1
                if item.method:
                    group.method[item.method] += 1
                if item.type_only:
                    group.type_only += 1
            group.omitted += file.omitted_imports
            if file.has_syntax_errors:
                group.errors += 1
        return tuple(
            ImportCoverageRow(
                language=language,
                root=root,
                status_counts=dict(sorted(group.status.items())),
                method_counts=dict(sorted(group.method.items())),
                type_only=group.type_only,
                omitted_imports=group.omitted,
                syntax_error_files=group.errors,
            )
            for (language, root), group in sorted(groups.items())
        )


@dataclass
class _Coverage:
    status: defaultdict[ResolutionStatus, int] = field(default_factory=lambda: defaultdict(int))
    method: defaultdict[str, int] = field(default_factory=lambda: defaultdict(int))
    type_only: int = 0
    omitted: int = 0
    errors: int = 0


def _unique_spans(spans: Iterable[CodeSpan]) -> tuple[CodeSpan, ...]:
    unique = {(s.path, s.start_line, s.end_line): s for s in spans}
    return tuple(unique[k] for k in sorted(unique))
