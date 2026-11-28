"""``system.merge`` (BE-27, stage 1, system analyses only) [POC: ``combine.py``].

Reads the stage-1/2 artifacts of every successful repo analysis (``ctx.system_inputs``, sorted by repository key)
and writes them once more with the repository key as path prefix (``backend/src/...``); every ``CodeSpan`` gets
``repo=<key>`` and keeps the repo's own commit SHA. Histories are merged newest first, authors by pseudonymous ID,
counts are summed. Import edges stay repo-internal; cross-repo edges only come from ``system.link``.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import ClassVar, TypeVar

from pydantic import BaseModel

from app.contracts.stages import Scope, Stage
from app.contracts.steps import SYSTEM_MERGED_KEYS
from app.domain.canonical import round_half_up
from app.domain.models.common import CodeSpan, Tier
from app.domain.models.contracts import InfraIndex, SpecEndpoints
from app.domain.models.dependencies import DependencyInventory, ManifestIndex
from app.domain.models.history import AuthorInfo, AuthorTable, CommitLog, RepoHead
from app.domain.models.inventory import FileInventory, LanguageShare, RepoProfile, Subsystem
from app.domain.models.parse import (
    DependencyEdges,
    ExternalPackageUsage,
    ExternalUsage,
    FunctionComplexityTable,
    ImportCoverage,
    LocTable,
    ParseCoverage,
    ResolutionStatus,
    TierCoverage,
    UniversalIndex,
    resolution_rate,
)
from app.domain.models.syntax import SyntaxIndex
from app.domain.models.testing import TestInventory
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.artifacts import ArtifactReader

T = TypeVar("T", bound=BaseModel)


def prefixed(key: str, path: str) -> str:
    return f"{key}/{path}" if path else key


def span(key: str, value: CodeSpan) -> CodeSpan:
    return value.model_copy(update={"path": prefixed(key, value.path), "repo": key})


def ref(key: str, value: str) -> str:
    """Path or ``file:``/``dir:`` entity ID with repo prefix."""
    for kind in ("file:", "dir:"):
        if value.startswith(kind):
            return kind + prefixed(key, value[len(kind) :])
    return prefixed(key, value)


def merge_head(parts: Mapping[str, RepoHead]) -> RepoHead:
    newest = max(parts.values(), key=lambda h: (h.committer_date, h.sha))
    oldest = min(parts.values(), key=lambda h: (h.first_commit_date, h.first_commit_sha))
    return newest.model_copy(
        update={
            "first_commit_sha": oldest.first_commit_sha,
            "first_commit_date": oldest.first_commit_date,
            "commit_count": sum(h.commit_count for h in parts.values()),
        }
    )


def merge_commits(parts: Mapping[str, CommitLog], head_sha: str) -> CommitLog:
    commits = [
        commit.model_copy(
            update={
                "files": tuple(
                    f.model_copy(
                        update={
                            "path": prefixed(key, f.path),
                            "old_path": prefixed(key, f.old_path) if f.old_path else None,
                        }
                    )
                    for f in commit.files
                )
            }
        )
        for key, log in parts.items()
        for commit in log.commits
    ]
    commits.sort(key=lambda c: (c.committer_date, c.sha), reverse=True)
    return CommitLog(
        head_sha=head_sha,
        commits=tuple(commits),
        includes_merges=any(p.includes_merges for p in parts.values()),
    )


def merge_authors(parts: Mapping[str, AuthorTable]) -> AuthorTable:
    merged: dict[str, AuthorInfo] = {}
    for table in parts.values():
        for a in table.authors:
            known = merged.get(a.id)
            merged[a.id] = (
                a
                if known is None
                else known.model_copy(
                    update={
                        "first_commit": min(known.first_commit, a.first_commit),
                        "last_commit": max(known.last_commit, a.last_commit),
                        "commits": known.commits + a.commits,
                        "is_bot": known.is_bot or a.is_bot,
                    }
                )
            )
    return AuthorTable(authors=tuple(merged[k] for k in sorted(merged)))


def merge_profile(parts: Mapping[str, RepoProfile]) -> RepoProfile:
    files: dict[str, int] = defaultdict(int)
    lines: dict[str, int] = defaultdict(int)
    for profile in parts.values():
        for lang in profile.languages:
            files[lang.language] += lang.files
            lines[lang.language] += lang.code_lines
    total = sum(lines.values())
    languages = tuple(
        LanguageShare(
            language=lang,
            files=files[lang],
            code_lines=lines[lang],
            share=round_half_up(lines[lang] / total, 5) if total else 0.0,
        )
        for lang in sorted(files, key=lambda x: (-lines[x], x))
    )
    subsystems: list[Subsystem] = []
    for key, profile in parts.items():
        dominant = max(profile.languages, key=lambda x: (x.code_lines, x.language), default=None)
        subsystems.append(
            Subsystem(name=key, root=key, language=dominant.language if dominant else "unknown")
        )
    types = {p.repo_type for p in parts.values()}

    def union(attr: str) -> tuple[str, ...]:
        return tuple(sorted({v for p in parts.values() for v in getattr(p, attr)}))

    return RepoProfile(
        repo_type=types.pop() if len(types) == 1 else "mixed",
        languages=languages,
        build_systems=union("build_systems"),
        ci_files=tuple(sorted(prefixed(k, f) for k, p in parts.items() for f in p.ci_files)),
        declared_standards=tuple(
            s.model_copy(update={"path": prefixed(k, s.path)})
            for k, p in parts.items()
            for s in p.declared_standards
        ),
        test_frameworks=union("test_frameworks"),
        subsystems=tuple(subsystems),
        manifests=tuple(sorted(prefixed(k, m) for k, p in parts.items() for m in p.manifests)),
        has_lockfiles=any(p.has_lockfiles for p in parts.values()),
        frameworks=union("frameworks"),
    )


def merge_parse_coverage(parts: Mapping[str, ParseCoverage]) -> ParseCoverage:
    files: dict[tuple[str, Tier], int] = defaultdict(int)
    lines: dict[tuple[str, Tier], int | None] = {}
    for coverage in parts.values():
        for row in coverage.rows:
            k = (row.language, row.tier)
            files[k] += row.files
            known = lines.get(k)
            lines[k] = row.code_lines if known is None else known + (row.code_lines or 0)
    rows = tuple(
        TierCoverage(language=lang, tier=tier, files=files[(lang, tier)], code_lines=lines.get((lang, tier)))
        for lang, tier in sorted(files, key=lambda k: (k[0], k[1].value))
    )

    def joined(attr: str) -> tuple[str, ...]:
        return tuple(sorted(prefixed(k, p) for k, c in parts.items() for p in getattr(c, attr)))

    return ParseCoverage(
        rows=rows,
        syntax_error_files=joined("syntax_error_files"),
        skipped_too_large=joined("skipped_too_large"),
        failed_files=joined("failed_files"),
    )


def merge_import_coverage(parts: Mapping[str, ImportCoverage]) -> ImportCoverage:
    rows = [
        row.model_copy(update={"root": prefixed(k, row.root.strip("/").removeprefix("."))})
        for k, coverage in parts.items()
        for row in coverage.rows
    ]
    totals: dict[ResolutionStatus, int] = defaultdict(int)
    for row in rows:
        for status, n in row.status_counts.items():
            totals[status] += n
    return ImportCoverage(
        rows=tuple(sorted(rows, key=lambda r: (r.root, r.language))),
        resolution_rate=resolution_rate(dict(totals)),
        languages_without_resolver=tuple(
            sorted({lang for c in parts.values() for lang in c.languages_without_resolver})
        ),
    )


def merge_external(parts: Mapping[str, ExternalUsage]) -> ExternalUsage:
    importers: dict[tuple[str, str], list[CodeSpan]] = defaultdict(list)
    type_only: dict[tuple[str, str], float] = defaultdict(float)
    for key, usage in parts.items():
        for package in usage.packages:
            k = (package.ecosystem, package.name)
            importers[k].extend(span(key, s) for s in package.importers)
            type_only[k] += package.type_only_share * len(package.importers)
    return ExternalUsage(
        packages=tuple(
            ExternalPackageUsage(
                ecosystem=eco,
                name=name,
                importers=tuple(sorted(importers[(eco, name)], key=lambda s: s.sort_key)),
                type_only_share=round_half_up(type_only[(eco, name)] / len(importers[(eco, name)]), 6)
                if importers[(eco, name)]
                else 0.0,
            )
            for eco, name in sorted(importers)
        )
    )


def _first_tool(parts: Mapping[str, BaseModel]) -> dict[str, str | None]:
    versions = sorted({str(v) for p in parts.values() if (v := getattr(p, "tool_version", None))})
    tools = sorted({str(t) for p in parts.values() if (t := getattr(p, "tool", None)) is not None})
    return {"tool": tools[0] if tools else None, "tool_version": ",".join(versions) or None}


MERGERS: dict[str, Callable[[dict[str, BaseModel]], BaseModel]] = {}


def merger(key: str, model: type[T]) -> Callable[[Callable[[dict[str, T]], BaseModel]], None]:
    def register(fn: Callable[[dict[str, T]], BaseModel]) -> None:
        MERGERS[key] = fn  # type: ignore[assignment]
        MODELS[key] = model

    return register


MODELS: dict[str, type[BaseModel]] = {}


@merger("inventory.files", FileInventory)
def _inventory(parts: dict[str, FileInventory]) -> BaseModel:
    files = [
        f.model_copy(update={"path": prefixed(k, f.path)}) for k, inv in parts.items() for f in inv.files
    ]
    return FileInventory(files=tuple(sorted(files, key=lambda f: f.path)))


@merger("metrics.loc", LocTable)
def _loc(parts: dict[str, LocTable]) -> BaseModel:
    files = [e.model_copy(update={"path": prefixed(k, e.path)}) for k, t in parts.items() for e in t.files]
    tool = _first_tool(parts)
    return LocTable(
        files=tuple(sorted(files, key=lambda e: e.path)),
        tool=tool["tool"] or "scc",
        tool_version=tool["tool_version"],
    )


@merger("universal.files", UniversalIndex)
def _universal(parts: dict[str, UniversalIndex]) -> BaseModel:
    files = [f.model_copy(update={"path": prefixed(k, f.path)}) for k, t in parts.items() for f in t.files]
    return UniversalIndex(
        files=tuple(sorted(files, key=lambda f: f.path)),
        minhash_permutations=max((p.minhash_permutations for p in parts.values()), default=0),
        shingle_size=max((p.shingle_size for p in parts.values()), default=0),
    )


@merger("complexity.functions", FunctionComplexityTable)
def _complexity(parts: dict[str, FunctionComplexityTable]) -> BaseModel:
    functions = [
        f.model_copy(update={"path": prefixed(k, f.path)}) for k, t in parts.items() for f in t.functions
    ]
    tool = _first_tool(parts)
    return FunctionComplexityTable(
        functions=tuple(sorted(functions, key=lambda f: (f.path, f.span.start_line, f.name))),
        tool=tool["tool"] or "lizard",
        tool_version=tool["tool_version"],
    )


@merger("syntax.files", SyntaxIndex)
def _syntax(parts: dict[str, SyntaxIndex]) -> BaseModel:
    files = [f.model_copy(update={"path": prefixed(k, f.path)}) for k, t in parts.items() for f in t.files]
    return SyntaxIndex(files=tuple(sorted(files, key=lambda f: f.path)))


@merger("coverage.parse", ParseCoverage)
def _parse_cov(parts: dict[str, ParseCoverage]) -> BaseModel:
    return merge_parse_coverage(parts)


@merger("deps.internal", DependencyEdges)
def _internal(parts: dict[str, DependencyEdges]) -> BaseModel:
    imports = [
        i.model_copy(
            update={
                "source": prefixed(k, i.source),
                "target": prefixed(k, i.target) if i.target is not None else None,
                "span": span(k, i.span),
            }
        )
        for k, t in parts.items()
        for i in t.imports
    ]
    imports.sort(key=lambda i: (i.source, i.span.sort_key, i.target or ""))
    return DependencyEdges(imports=tuple(imports))


@merger("deps.external_usage", ExternalUsage)
def _external(parts: dict[str, ExternalUsage]) -> BaseModel:
    return merge_external(parts)


@merger("coverage.imports", ImportCoverage)
def _import_cov(parts: dict[str, ImportCoverage]) -> BaseModel:
    return merge_import_coverage(parts)


@merger("deps.inventory", DependencyInventory)
def _deps(parts: dict[str, DependencyInventory]) -> BaseModel:
    packages = [
        p.model_copy(update={"manifest_path": prefixed(k, p.manifest_path) if p.manifest_path else None})
        for k, inv in parts.items()
        for p in inv.packages
    ]
    tool = _first_tool(parts)
    return DependencyInventory(
        packages=tuple(
            sorted(packages, key=lambda p: (p.manifest_path or "", p.ecosystem, p.name, p.version or ""))
        ),
        tool=tool["tool"] or "syft",
        tool_version=tool["tool_version"],
    )


@merger("deps.manifests", ManifestIndex)
def _manifests(parts: dict[str, ManifestIndex]) -> BaseModel:
    manifests = [
        m.model_copy(update={"path": prefixed(k, m.path)}) for k, t in parts.items() for m in t.manifests
    ]
    return ManifestIndex(manifests=tuple(sorted(manifests, key=lambda m: m.path)))


@merger("tests.inventory", TestInventory)
def _tests(parts: dict[str, TestInventory]) -> BaseModel:
    files = [
        f.model_copy(
            update={
                "path": prefixed(k, f.path),
                "referenced_files": tuple(ref(k, r) for r in f.referenced_files),
            }
        )
        for k, t in parts.items()
        for f in t.files
    ]
    return TestInventory(files=tuple(sorted(files, key=lambda f: f.path)))


@merger("contracts.specs", SpecEndpoints)
def _specs(parts: dict[str, SpecEndpoints]) -> BaseModel:
    return SpecEndpoints(
        files=tuple(
            f.model_copy(update={"path": prefixed(k, f.path)}) for k, s in parts.items() for f in s.files
        ),
        endpoints=tuple(
            e.model_copy(
                update={
                    "spec_span": span(k, e.spec_span),
                    "implemented_by": prefixed(k, e.implemented_by) if e.implemented_by else None,
                }
            )
            for k, s in parts.items()
            for e in s.endpoints
        ),
    )


@merger("infra.services", InfraIndex)
def _infra(parts: dict[str, InfraIndex]) -> BaseModel:
    return InfraIndex(
        services=tuple(
            s.model_copy(update={"source": span(k, s.source)}) for k, i in parts.items() for s in i.services
        ),
        urls=tuple(
            u.model_copy(update={"source": span(k, u.source)}) for k, i in parts.items() for u in i.urls
        ),
    )


@merger("history.authors", AuthorTable)
def _authors(parts: dict[str, AuthorTable]) -> BaseModel:
    return merge_authors(parts)


@merger("repo.profile", RepoProfile)
def _profile(parts: dict[str, RepoProfile]) -> BaseModel:
    return merge_profile(parts)


EMPTY: dict[str, Callable[[], BaseModel]] = {
    "history.authors": lambda: AuthorTable(authors=()),
    "inventory.files": lambda: FileInventory(files=()),
    "repo.profile": lambda: RepoProfile(repo_type="mixed", languages=()),
    "metrics.loc": lambda: LocTable(files=()),
    "universal.files": lambda: UniversalIndex(files=()),
    "complexity.functions": lambda: FunctionComplexityTable(functions=()),
    "syntax.files": lambda: SyntaxIndex(files=()),
    "coverage.parse": lambda: ParseCoverage(rows=()),
    "deps.internal": lambda: DependencyEdges(imports=()),
    "deps.external_usage": lambda: ExternalUsage(packages=()),
    "coverage.imports": lambda: ImportCoverage(rows=()),
    "deps.inventory": lambda: DependencyInventory(packages=()),
    "deps.manifests": lambda: ManifestIndex(manifests=()),
    "tests.inventory": lambda: TestInventory(files=()),
    "contracts.specs": lambda: SpecEndpoints(files=(), endpoints=()),
    "infra.services": lambda: InfraIndex(services=(), urls=()),
}


def merge_all(readers: Mapping[str, ArtifactReader]) -> dict[str, BaseModel]:
    """All ``SYSTEM_MERGED_KEYS`` from the repo analyses (sorted by key); a key missing everywhere is empty."""
    keys = sorted(readers)
    heads = {k: h for k in keys if (h := readers[k].maybe("repo.head", RepoHead)) is not None}
    if not heads:
        raise ValueError("system.merge needs repo.head of at least one repo analysis")
    head = merge_head(heads)
    out: dict[str, BaseModel] = {"repo.head": head}
    logs = {k: c for k in keys if (c := readers[k].maybe("history.commits", CommitLog)) is not None}
    out["history.commits"] = merge_commits(logs, head.sha)
    for key, fn in MERGERS.items():
        model = MODELS[key]
        parts = {k: v for k in keys if (v := readers[k].maybe(key, model)) is not None}
        out[key] = fn(parts) if parts else EMPTY[key]()
    missing = set(SYSTEM_MERGED_KEYS) - set(out)
    if missing:
        raise RuntimeError(f"system.merge has no merger for {sorted(missing)}")
    return {k: out[k] for k in SYSTEM_MERGED_KEYS}


@register_step
class SystemMergeStep(PipelineStep):
    id: ClassVar[str] = "system.merge"
    module_id: ClassVar[str] = "be-27"
    stage = Stage.REPOSITORY
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    provides: ClassVar[tuple[str, ...]] = SYSTEM_MERGED_KEYS
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"system"})
    Params: ClassVar[type[StepParams]] = StepParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        return StepResult(artifacts=merge_all(ctx.system_inputs))
