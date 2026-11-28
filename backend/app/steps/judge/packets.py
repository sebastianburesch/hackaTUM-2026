"""``judge.packets`` (BE-23): one compact, **closed** ``EvidencePacket`` per candidate (Steckbrief BE-23).

Contents: facts with deterministic refs ``F1…`` (value, label, context: percentile, threshold, rank …), concern
tags, responsibilities and LCOM4 components (BE-12 ``design.classes``), involved entities, up to 8 neighbours with
role (``model.graph``), code excerpts with line numbers (±10 lines context, max. 60 lines per packet). Excerpts come
from the checkout (``ctx.read_source``) or, without a workdir, from the stored evidence snippets
(``findings.snippets``). The packet contains every fact and excerpt it references and nothing beyond; whole files
or the repository are never sent. A token cap (≈ chars / 4) drops the least important parts deterministically.
"""

from collections.abc import Callable
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.canonical import canonical_json
from app.domain.models.analysis import ClassDesign, ClassDesignTable
from app.domain.models.common import CodeSpan
from app.domain.models.findings import Finding, FindingList, SnippetSet
from app.domain.models.graph import CodeGraph
from app.domain.models.llm import (
    EvidenceFact,
    EvidencePacket,
    EvidencePacketSet,
    EvidenceSnippet,
    JudgeCandidates,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.judge._common import estimate_tokens

CONTEXT_LINES = 10
MAX_SNIPPET_LINES = 60
MAX_NEIGHBOURS = 8
MAX_FACTS = 12

SourceLines = Callable[[str], dict[int, str] | None]
"""Path → {line number: text} (``None`` = file not available)."""


class PacketParams(StepParams):
    max_packet_tokens: int = Field(default=1100, ge=200)
    """Data part of the request; together with the ≈ 400-token prompt this stays below 1,500 input tokens."""
    context_lines: int = Field(default=CONTEXT_LINES, ge=0)
    max_snippet_lines: int = Field(default=MAX_SNIPPET_LINES, ge=1)


def _facts(finding: Finding) -> tuple[EvidenceFact, ...]:
    facts = []
    for index, fact in enumerate(finding.facts[:MAX_FACTS], start=1):
        context: dict[str, float | int | str | None] = {}
        if fact.context is not None:
            context = {k: v for k, v in fact.context.model_dump().items() if v is not None}
        if fact.unit:
            context["unit"] = fact.unit
        facts.append(
            EvidenceFact(
                ref=f"F{index}", fact_id=fact.id, label=fact.label, value=fact.value, context=context
            )
        )
    return tuple(facts)


def _class_of(finding: Finding, classes: ClassDesignTable | None) -> ClassDesign | None:
    if classes is None:
        return None
    by_id = {c.class_id: c for c in classes.classes}
    for entity in finding.entity_ids:
        if entity in by_id:
            return by_id[entity]
    if finding.primary_span is not None:
        in_file = [c for c in classes.classes if c.file_path == finding.primary_span.path]
        if len(in_file) == 1:
            return in_file[0]
    return None


def _neighbours(finding: Finding, graph: CodeGraph | None) -> tuple[tuple[str, str], ...]:
    if graph is None or not finding.entity_ids:
        return ()
    focus = finding.entity_ids[0]
    found: set[tuple[str, str]] = set()
    for edge in graph.edges:
        if edge.kind.value == "contains":
            continue
        if edge.source == focus and edge.target != focus:
            found.add((edge.target, f"{edge.kind.value}:out"))
        elif edge.target == focus and edge.source != focus:
            found.add((edge.source, f"{edge.kind.value}:in"))
    return tuple(sorted(found))[:MAX_NEIGHBOURS]


def _windows(spans: tuple[CodeSpan, ...], context: int) -> list[tuple[str, int, int]]:
    """Merged (path, start, end) windows of ±context lines, in span order (primary first)."""
    windows: list[tuple[str, int, int]] = []
    for span in spans:
        start, end = max(1, span.start_line - context), span.end_line + context
        for i, (path, s, e) in enumerate(windows):
            if path == span.path and start <= e + 1 and end >= s - 1:
                windows[i] = (path, min(s, start), max(e, end))
                break
        else:
            windows.append((span.path, start, end))
    return windows


def _snippets(
    finding: Finding, source: SourceLines, context: int, max_lines: int
) -> tuple[EvidenceSnippet, ...]:
    primary: tuple[CodeSpan, ...] = (finding.primary_span,) if finding.primary_span is not None else ()
    spans = primary + tuple(s for s in finding.all_spans if s != finding.primary_span)
    budget = max_lines
    result: list[EvidenceSnippet] = []
    for path, start, end in _windows(spans, context):
        if budget <= 0:
            break
        lines = source(path)
        if not lines:
            continue
        available = [n for n in range(start, end + 1) if n in lines][:budget]
        if not available:
            continue
        start, end = available[0], available[-1]
        code = "\n".join(f"{n}: {lines[n]}" for n in available)
        result.append(
            EvidenceSnippet(ref=f"S{len(result) + 1}", path=path, start_line=start, end_line=end, code=code)
        )
        budget -= len(available)
    return tuple(result)


def _tokens(packet: EvidencePacket) -> int:
    return estimate_tokens(canonical_json(packet).decode("utf-8"))


def build_packet(
    finding: Finding,
    *,
    source: SourceLines,
    classes: ClassDesignTable | None = None,
    graph: CodeGraph | None = None,
    max_tokens: int = 1100,
    context_lines: int = CONTEXT_LINES,
    max_snippet_lines: int = MAX_SNIPPET_LINES,
) -> EvidencePacket:
    design = _class_of(finding, classes)
    packet = EvidencePacket(
        fingerprint=finding.fingerprint,
        rule_id=finding.rule_id,
        title=finding.title,
        facts=_facts(finding),
        snippets=_snippets(finding, source, context_lines, max_snippet_lines),
        entities=finding.entity_ids,
        neighbours=_neighbours(finding, graph),
        concerns=tuple(sorted(design.concerns)) if design else (),
        responsibilities=design.responsibilities if design else (),
        lcom4_components=design.lcom4_components if design else (),
    )
    # Token cap: drop the least important parts first (deterministic order).
    while _tokens(packet) > max_tokens:
        if packet.lcom4_components:
            packet = packet.model_copy(update={"lcom4_components": ()})
        elif packet.neighbours:
            packet = packet.model_copy(update={"neighbours": packet.neighbours[:-1]})
        elif len(packet.snippets) > 1:
            packet = packet.model_copy(update={"snippets": packet.snippets[:-1]})
        elif packet.snippets and packet.snippets[0].end_line > packet.snippets[0].start_line:
            s = packet.snippets[0]
            lines = s.code.split("\n")[: max(1, (s.end_line - s.start_line + 1) // 2)]
            shorter = s.model_copy(
                update={"end_line": s.start_line + len(lines) - 1, "code": "\n".join(lines)}
            )
            packet = packet.model_copy(update={"snippets": (shorter,)})
        elif len(packet.facts) > 1:
            packet = packet.model_copy(update={"facts": packet.facts[:-1]})
        else:
            break
    return packet


def snippet_source(snippets: SnippetSet | None) -> SourceLines:
    """Lines from the stored evidence snippets (only lines that are actually stored)."""
    by_path: dict[str, dict[int, str]] = {}
    for snippet in snippets.snippets if snippets else ():
        lines = by_path.setdefault(snippet.path, {})
        for offset, text in enumerate(snippet.content.split("\n")):
            line = snippet.start_line + offset
            if line <= snippet.end_line:
                lines.setdefault(line, text)

    def source(path: str) -> dict[int, str] | None:
        return by_path.get(path) or None

    return source


@register_step
class JudgePacketsStep(PipelineStep):
    id: ClassVar[str] = "judge.packets"
    module_id: ClassVar[str] = "be-23"
    stage = Stage.JUDGE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("judge.candidates", "findings.ranked_input")
    optional_requires: ClassVar[tuple[str, ...]] = (
        "design.classes",
        "model.graph",
        "model.modules",
        "findings.snippets",
    )
    provides: ClassVar[tuple[str, ...]] = ("judge.packets",)
    Params: ClassVar[type[StepParams]] = PacketParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, PacketParams)
        candidates = ctx.inputs.get("judge.candidates", JudgeCandidates)
        findings = {f.fingerprint: f for f in ctx.inputs.get("findings.ranked_input", FindingList).findings}
        classes = ctx.inputs.maybe("design.classes", ClassDesignTable)
        graph = ctx.inputs.maybe("model.graph", CodeGraph)
        source = self._source(ctx)
        packets = tuple(
            build_packet(
                findings[fp],
                source=source,
                classes=classes,
                graph=graph,
                max_tokens=params.max_packet_tokens,
                context_lines=params.context_lines,
                max_snippet_lines=params.max_snippet_lines,
            )
            for fp in candidates.fingerprints
            if fp in findings
        )
        return StepResult(artifacts={"judge.packets": EvidencePacketSet(packets=packets)})

    def _source(self, ctx: StepContext) -> SourceLines:
        snippets = ctx.inputs.maybe("findings.snippets", SnippetSet)
        stored = snippet_source(snippets)
        if ctx.workdir is None or ctx.analysis.kind == "system":
            return stored
        cache: dict[str, dict[int, str] | None] = {}

        def from_checkout(path: str) -> dict[int, str] | None:
            if path not in cache:
                try:
                    text = ctx.read_source(path).decode("utf-8", "replace")
                    cache[path] = dict(enumerate(text.splitlines(), start=1))
                except (OSError, ValueError, PermissionError):
                    cache[path] = stored(path)
            return cache[path]

        return from_checkout
