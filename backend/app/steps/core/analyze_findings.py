"""``analyze.findings`` (Abschnitt 12.6): consolidate all ``findings/*``.

- check fingerprints, deduplicate (first producing step by ID wins; conflicts are logged)
- enforce the dimension from the rule catalog
- compute ``production_weight`` (inventory roles + ``non_production.yaml``)
- permalinks via the ``LinkProvider``
- graph linking: ``entity_ids``/``edge_ids`` from the evidence spans [MVP: ``link_to_graph``]
- evidence snippets: merged, ±3 lines context, max. 80 lines (artifact ``findings.snippets``)
"""

from collections import defaultdict
from collections.abc import Iterable
from typing import ClassVar

from pydantic import Field

from app.contracts.artifacts import Key
from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import FINGERPRINT_VERSION
from app.domain.ids import file_id
from app.domain.models.common import CodeSpan, Dimension
from app.domain.models.findings import (
    MAX_SNIPPET_LINES,
    Finding,
    FindingLinks,
    FindingList,
    Snippet,
    SnippetSet,
    SpanLink,
)
from app.domain.models.graph import CodeGraph
from app.domain.models.inventory import FileClass, FileInventory, SourceRole
from app.pipeline.context import StepContext
from app.pipeline.findings import NON_PRODUCTION_WEIGHT
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

CONTEXT_LINES = 3
MAX_SPAN_LINKS = 50


class AnalyzeFindingsParams(StepParams):
    context_lines: int = Field(default=CONTEXT_LINES, ge=0, le=10)
    max_span_links: int = Field(default=MAX_SPAN_LINKS, ge=1)


@register_step
class AnalyzeFindingsStep(PipelineStep):
    id: ClassVar[str] = "analyze.findings"
    module_id: ClassVar[str] = "backbone"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = f"1-{FINGERPRINT_VERSION}"
    optional_requires: ClassVar[tuple[str, ...]] = (
        "findings/*",
        Key.INVENTORY_FILES,
        Key.MODEL_GRAPH,
        Key.MODEL_MODULES,
    )
    provides: ClassVar[tuple[str, ...]] = (Key.FINDINGS_ALL, Key.FINDINGS_SNIPPETS)
    Params = AnalyzeFindingsParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, AnalyzeFindingsParams)
        inventory = ctx.inputs.maybe(Key.INVENTORY_FILES, FileInventory)
        graph = ctx.inputs.maybe(Key.MODEL_GRAPH, CodeGraph)
        collected: dict[str, Finding] = {}
        conflicts = 0
        for key in ctx.inputs.keys("findings/*"):
            for finding in ctx.inputs.get(key, FindingList).findings:
                if finding.fingerprint in collected:
                    conflicts += 1
                    ctx.log.warning("duplicate_fingerprint", fingerprint=finding.fingerprint, step=key)
                    continue
                collected[finding.fingerprint] = finding

        roles = self._roles(inventory)
        file_entities = {e.id for e in graph.entities} if graph is not None else set()
        edges_by_span = self._edges_by_evidence(graph)
        consolidated: list[Finding] = []
        for fingerprint in sorted(collected):
            finding = collected[fingerprint]
            rule = ctx.rules.rule(finding.rule_id)
            dimension = finding.dimension if rule.dimension == "per_rule" else Dimension(rule.dimension)
            spans = finding.all_spans
            entity_ids = set(finding.entity_ids)
            edge_ids = set(finding.edge_ids)
            for span in spans:
                fid = file_id(span.path)
                if fid in file_entities:
                    entity_ids.add(fid)
                edge_ids.update(edges_by_span.get((span.path, span.start_line), ()))
            consolidated.append(
                finding.model_copy(
                    update={
                        "dimension": dimension,
                        "category": finding.category or rule.category,
                        "production_weight": self._production_weight(ctx, spans, roles),
                        "entity_ids": tuple(sorted(entity_ids)),
                        "edge_ids": tuple(sorted(edge_ids)),
                        "links": self._links(ctx, finding, spans, params.max_span_links),
                    }
                )
            )
        snippets = self._snippets(ctx, consolidated, inventory, params.context_lines)
        return StepResult(
            artifacts={
                Key.FINDINGS_ALL: FindingList(findings=tuple(consolidated)),
                Key.FINDINGS_SNIPPETS: SnippetSet(snippets=snippets),
            },
            message=f"findings={len(consolidated)} duplicates={conflicts} snippets={len(snippets)}",
        )

    @staticmethod
    def _roles(inventory: FileInventory | None) -> dict[str, tuple[FileClass, SourceRole | None]]:
        if inventory is None:
            return {}
        return {f.path: (f.file_class, f.role) for f in inventory.files}

    @staticmethod
    def _production_weight(
        ctx: StepContext, spans: Iterable[CodeSpan], roles: dict[str, tuple[FileClass, SourceRole | None]]
    ) -> float:
        paths = [s.path for s in spans]
        if not paths:
            return 1.0
        filt = ctx.findings.non_production

        def non_production(path: str) -> bool:
            file_class, role = roles.get(path, (None, None))
            if file_class is FileClass.TEST or role in (SourceRole.TOOLING, SourceRole.EXAMPLE):
                return True
            if file_class in (FileClass.DOCS, FileClass.CONFIG):
                return True
            return filt.is_non_production(path)

        return NON_PRODUCTION_WEIGHT if all(non_production(p) for p in paths) else 1.0

    @staticmethod
    def _edges_by_evidence(graph: CodeGraph | None) -> dict[tuple[str, int], tuple[str, ...]]:
        if graph is None:
            return {}
        index: dict[tuple[str, int], set[str]] = defaultdict(set)
        for edge in graph.edges:
            for span in edge.evidence:
                index[(span.path, span.start_line)].add(edge.id)
        return {k: tuple(sorted(v)) for k, v in index.items()}

    @staticmethod
    def _links(ctx: StepContext, finding: Finding, spans: tuple[CodeSpan, ...], limit: int) -> FindingLinks:
        primary = ctx.links.file_url(finding.primary_span) if finding.primary_span is not None else None
        span_links = tuple(SpanLink(span=s, url=ctx.links.file_url(s)) for s in spans[:limit])
        commit_span = finding.primary_span or (spans[0] if spans else None)
        commit = ctx.links.commit_url(commit_span.repo, commit_span.commit_sha) if commit_span else None
        return FindingLinks(primary=primary, spans=span_links, commit=commit)

    @staticmethod
    def _snippets(
        ctx: StepContext, findings: list[Finding], inventory: FileInventory | None, context: int
    ) -> tuple[Snippet, ...]:
        if ctx.workdir is None:
            return ()
        languages = {f.path: f.language for f in inventory.files} if inventory is not None else {}
        ranges: dict[tuple[str, str, str], list[tuple[int, int]]] = defaultdict(list)
        for finding in findings:
            if finding.rule_id == "SEC-003" or "secret" in finding.tags:
                continue  # never copy secret lines into snippets (Abschnitt 2.6, CCR-0118)
            for span in finding.all_spans:
                ranges[(span.repo, span.path, span.commit_sha)].append((span.start_line, span.end_line))
        snippets: list[Snippet] = []
        for (repo, path, sha), spans in sorted(ranges.items()):
            try:
                lines = (
                    ctx.read_source(_repo_relative_path(repo, path))
                    .decode("utf-8", errors="replace")
                    .splitlines()
                )
            except (OSError, ValueError, PermissionError):
                continue
            for start, end in _merge(spans, context, len(lines)):
                snippets.append(
                    Snippet(
                        repo=repo,
                        path=path,
                        start_line=start,
                        end_line=end,
                        commit_sha=sha,
                        language=languages.get(path),
                        content="\n".join(lines[start - 1 : end]),
                    )
                )
        return tuple(snippets)


def _repo_relative_path(repo: str, path: str) -> str:
    return path[len(repo) + 1 :] if repo and path.startswith(repo + "/") else path


def _merge(spans: list[tuple[int, int]], context: int, line_count: int) -> list[tuple[int, int]]:
    """Merge overlapping/adjacent ranges (with ±context) and split them into chunks of ≤ 80 lines."""
    if line_count == 0:
        return []
    expanded = sorted(
        (max(1, s - context), min(line_count, max(s, e) + context)) for s, e in spans if s <= line_count
    )
    merged: list[tuple[int, int]] = []
    for start, end in expanded:
        if merged and start <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    chunks: list[tuple[int, int]] = []
    for start, end in merged:
        while end - start + 1 > MAX_SNIPPET_LINES:
            chunks.append((start, start + MAX_SNIPPET_LINES - 1))
            start += MAX_SNIPPET_LINES
        chunks.append((start, end))
    return chunks
