"""``analyze.dead_code`` (BE-16, [POC: ``measures.dead_code``]) → ``MNT-001`` as **Kandidat** (confidence 0.5),
grouped per module.

A file is a candidate when it is a precisely parsed production file and
- has no incoming code edge from another file (``model.graph``: imports, references, type use, calls, inheritance;
  also via the classes/functions it contains),
- was not changed in the window (``history.commits``; without history this criterion is dropped → ``reduced``),
- exposes no endpoints or messaging (``syntax.files``, ``contracts.index``),
- is no entry point by name (``main|index|app|server|setup|config|module|routes|bootstrap|__init__|…``),
- carries no framework wiring annotation (``Component``, ``Service``, ``Controller``, ``Injectable``, ``Entity``…),
- does not lie on a migration or script path.
"""

import posixpath
import re
from collections import defaultdict
from datetime import timedelta
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import grouped_anchor
from app.domain.ids import file_id, path_of
from app.domain.models.common import Tier
from app.domain.models.contracts import ContractIndex
from app.domain.models.findings import Finding
from app.domain.models.graph import CodeGraph, EdgeKind, Entity, ModulePartition
from app.domain.models.history import CommitLog
from app.domain.models.inventory import FileClass, FileInventory, SourceRole
from app.domain.models.syntax import SyntaxFile, SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.quality._common import (
    REPO,
    fact,
    file_span,
    metric_table,
    module_lookup,
    module_names,
    note,
    r6,
)

ENTRY_POINT = re.compile(
    r"^(main|index|app|application|server|setup|config|configuration|module|routes?|router|bootstrap|__init__|"
    r"__main__|manage|wsgi|asgi|cli|conftest|polyfills|environment|settings|urls|startup|program|init)$",
    re.I,
)
ENTRY_SUFFIX = re.compile(r"(Application|Main|Config|Configuration|Module|Routes|Bootstrap)$")
WIRING = frozenset(
    {
        "Component",
        "Service",
        "Configuration",
        "Controller",
        "RestController",
        "ControllerAdvice",
        "RestControllerAdvice",
        "Injectable",
        "Entity",
        "Embeddable",
        "MappedSuperclass",
        "Repository",
        "NgModule",
        "Directive",
        "Pipe",
        "Bean",
        "SpringBootApplication",
        "WebFilter",
        "WebServlet",
        "WebListener",
        "Named",
        "Singleton",
        "ApplicationScoped",
        "RequestScoped",
        "Path",
        "Mapper",
        "EventListener",
        "Scheduled",
        "KafkaListener",
        "RabbitListener",
        "JmsListener",
        "Aspect",
        "ConfigurationProperties",
        "Converter",
    }
)
SCRIPT_PATH = re.compile(
    r"(^|/)(migrations?|db/migrate|flyway|liquibase|scripts?|bin|tools?|seeds?)(/|$)", re.I
)
CODE_EDGES = (EdgeKind.IMPORTS, EdgeKind.REFERENCES, EdgeKind.USES_TYPE, EdgeKind.CALLS, EdgeKind.INHERITS)


def file_of_entity(graph: CodeGraph) -> dict[str, str]:
    """Entity ID → path of the file that contains it (files map to themselves)."""
    index = graph.entity_index
    result: dict[str, str] = {}
    for entity in graph.entities:
        current: Entity | None = entity
        seen: set[str] = set()
        while current is not None and current.id not in seen:
            path = path_of(current.id) if current.id.startswith("file:") else None
            if path is not None:
                result[entity.id] = path
                break
            seen.add(current.id)
            current = index.get(current.parent_id) if current.parent_id else None
    return result


def has_wiring(syntax: SyntaxFile) -> bool:
    annotations = {a.rsplit(".", 1)[-1] for t in syntax.types for a in t.annotations}
    annotations |= {a.rsplit(".", 1)[-1] for f in syntax.functions for a in f.annotations}
    return bool(annotations & WIRING)


def is_entry_point(path: str) -> bool:
    stem = posixpath.basename(path).split(".", 1)[0]
    return bool(ENTRY_POINT.match(stem) or ENTRY_SUFFIX.search(stem))


class DeadCodeParams(StepParams):
    window_days: int = Field(default=365, ge=1)
    max_findings: int = Field(default=10, ge=0)
    max_occurrences: int = Field(default=30, ge=1)


@register_step
class DeadCodeStep(PipelineStep):
    id: ClassVar[str] = "analyze.dead_code"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("model.graph", "syntax.files")
    optional_requires: ClassVar[tuple[str, ...]] = (
        "inventory.files",
        "history.commits",
        "contracts.index",
        "model.modules",
    )
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.dead_code", "findings/analyze.dead_code")
    Params: ClassVar[type[StepParams]] = DeadCodeParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, DeadCodeParams)
        graph = ctx.inputs.get("model.graph", CodeGraph)
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        inventory = ctx.inputs.maybe("inventory.files", FileInventory)
        log = ctx.inputs.maybe("history.commits", CommitLog)
        contracts = ctx.inputs.maybe("contracts.index", ContractIndex)
        owner = file_of_entity(graph)
        incoming: set[str] = set()
        for edge in graph.edges_of_kind(*CODE_EDGES):
            source, target = owner.get(edge.source), owner.get(edge.target)
            if target is not None and source != target:
                incoming.add(target)
        changed: set[str] | None = None
        if log is not None:
            start = ctx.clock.now() - timedelta(days=params.window_days)
            changed = {
                path
                for commit in log.commits
                if commit.committer_date > start and not commit.is_mass_change
                for change in commit.files
                for path in (change.path, change.old_path)
                if path
            }
        exposed: set[str] = set()
        if contracts is not None:
            exposed |= {e.span.path for e in contracts.endpoints}
            exposed |= {s.path for t in contracts.topics for s in (*t.producers, *t.consumers)}
        files = inventory.by_path() if inventory is not None else {}
        non_production = ctx.findings.non_production
        candidates: list[tuple[str, int]] = []
        considered = 0
        for item in syntax.files:
            info = files.get(item.path)
            if item.tier is not Tier.PRECISE or item.is_test or item.is_generated:
                continue
            if info is not None and (
                info.file_class is not FileClass.SOURCE or info.role is SourceRole.TOOLING
            ):
                continue
            # tooling and test paths are no production code; example paths still count (a package named
            # ``de.example`` must not switch the analysis off)
            if non_production.tooling.matches(item.path) or non_production.test.matches(item.path):
                continue
            if SCRIPT_PATH.search(item.path):
                continue
            considered += 1
            if (
                item.path in incoming
                or item.path in exposed
                or (changed is not None and item.path in changed)
            ):
                continue
            if item.endpoints or item.messages or is_entry_point(item.path) or has_wiring(item):
                continue
            entity = graph.entity_index.get(file_id(item.path))
            size = entity.span.end_line if entity is not None and entity.span is not None else 1
            candidates.append((item.path, size))
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        module_of = module_lookup(partition)
        groups: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for path, size in candidates:
            groups[module_of(path) or REPO].append((path, size))
        candidate_lines = sum(size for _, size in candidates)
        rows: list[tuple[str, str, float | None]] = [
            ("dead_code_candidates", REPO, float(len(candidates))),
            ("dead_code_lines", REPO, float(candidate_lines)),
            ("dead_code_share", REPO, r6(len(candidates) / considered) if considered else None),
        ]
        rows += [("dead_code_candidates", m, float(len(items))) for m, items in groups.items() if m != REPO]
        findings = self._findings(ctx, params, groups, partition)
        coverage = None
        if changed is None:
            coverage = note(
                self, "reduced", "without history.commits: the criterion 'no change in the window' is dropped"
            )
        return StepResult(findings=findings, metrics=metric_table(self.id, rows), coverage=coverage)

    def _findings(
        self,
        ctx: StepContext,
        params: DeadCodeParams,
        groups: dict[str, list[tuple[str, int]]],
        partition: ModulePartition | None,
    ) -> tuple[Finding, ...]:
        names = module_names(partition)
        fb = ctx.findings.for_step(self)
        ranked = sorted(groups.items(), key=lambda kv: (-sum(s for _, s in kv[1]), kv[0]))[
            : params.max_findings
        ]
        for module, items in ranked:
            items = sorted(items)
            occurrences = tuple(file_span(ctx, path, size) for path, size in items[: params.max_occurrences])
            fb.add(
                rule_id="MNT-001",
                entities=(module, *(file_id(p) for p, _ in items[: params.max_occurrences])),
                facts=(
                    fact(
                        self,
                        "dead_code_candidates",
                        module,
                        len(items),
                        f"{len(items)} files without an incoming dependency and without a change in the window",
                        unit="files",
                        spans=occurrences[:5],
                    ),
                ),
                occurrences=occurrences,
                anchor=grouped_anchor("dead_code", module),
                template_vars={
                    "module": names.get(module, "Repository"),
                    "count": len(items),
                    "lines": sum(s for _, s in items),
                    "files": ", ".join(posixpath.basename(p) for p, _ in items[:5]),
                    "window_days": params.window_days,
                },
            )
        return fb.build()
