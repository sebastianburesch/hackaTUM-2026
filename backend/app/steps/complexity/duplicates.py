"""Exact clone reports from JSCPD and near-duplicates from MinHash."""

import hashlib
import json
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import Field

from app.contracts.stages import Scope
from app.domain.algorithms.similarity import MAX_HASH, estimate_jaccard, lsh_candidates
from app.domain.ids import file_id, repo_id
from app.domain.models.analysis import Clone, CloneIndex, NearDuplicateIndex, NearDuplicatePair
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.graph import ModulePartition
from app.domain.models.inventory import FileInventory
from app.domain.models.parse import LocTable, UniversalFunction, UniversalIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult, ToolUnavailableError
from app.ports.tools import ToolFailed, ToolInvocation, ToolName
from app.steps.complexity.profiles import ComplexityStep


class CloneParams(StepParams):
    min_tokens: int = Field(default=50, ge=1)
    findings_limit: int = Field(default=10, ge=1)


def clone_regions(
    ctx: StepContext, row: dict[str, Any], paths: dict[str, tuple[str, int]]
) -> tuple[CodeSpan, ...]:
    regions = []
    for key in ("firstFile", "secondFile"):
        item = row.get(key)
        if not isinstance(item, dict):
            return ()
        source = paths.get(Path(str(item.get("name", ""))).name)
        if source is None:
            return ()
        path, line_count = source
        start, end = item.get("start"), item.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or not 1 <= start <= end <= line_count:
            return ()
        regions.append(ctx.span(path, LineSpan(start_line=start, end_line=end)))
    return tuple(sorted(set(regions), key=lambda span: (span.path, span.start_line, span.end_line)))


def clone_share(merged: set[int], known_code: int) -> float | None:
    return min(len(merged) / known_code, 1.0) if known_code > 0 else None


@register_step
class ExactDuplicates(ComplexityStep):
    id = "analyze.duplication"
    scope = Scope.SNAPSHOT
    requires = ("inventory.files",)
    optional_requires = ("model.modules", "metrics.loc")
    provides = ("duplication.clones", "metrics/analyze.duplication", "findings/analyze.duplication")
    Params = CloneParams
    optional = True
    tools = (ToolName.JSCPD,)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, CloneParams)
        version = ctx.tools.version(ToolName.JSCPD)
        if version is None:
            raise ToolUnavailableError(ToolName.JSCPD)
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        loc = ctx.inputs.maybe("metrics.loc", LocTable)
        modules = ctx.inputs.maybe("model.modules", ModulePartition)
        input_dir = ctx.scratch / "sources"
        input_dir.mkdir(exist_ok=True)
        names: dict[str, tuple[str, int]] = {}
        for index, item in enumerate(inventory.analyzed()):
            ext = PurePosixPath(item.path).suffix.lower()
            if not ext.removeprefix(".").isalnum() or len(ext) > 20:
                continue
            payload = (
                ctx.git.read_blob(item.blob, max(item.size, 1))
                if ctx.git
                else ctx.read_source(item.path, max(item.size, 1))
            )
            name = f"{index}{ext}"
            (input_dir / name).write_bytes(payload)
            names[name] = (item.path, len(payload.splitlines()))
        data: dict[str, Any] = {}
        if names:
            result = ctx.tools.run(
                ToolInvocation(
                    tool=ToolName.JSCPD,
                    cwd=ctx.scratch,
                    timeout_s=240,
                    args=(
                        "sources",
                        "--reporters",
                        "json",
                        "--output",
                        "reports",
                        "--min-tokens",
                        str(params.min_tokens),
                        "--silent",
                    ),
                )
            )
            if result.exit_code != 0:
                raise ToolFailed(ToolName.JSCPD, result.exit_code, b"JSCPD scan failed")
            report = ctx.scratch / "reports" / "jscpd-report.json"
            with report.open("rb") as handle:
                payload = handle.read(32 * 1024 * 1024 + 1)
            if len(payload) > 32 * 1024 * 1024:
                raise ValueError("JSCPD report exceeded 32 MiB")
            data = json.loads(payload)
        clones = {}
        dup_lines: dict[str, set[int]] = defaultdict(set)
        for row in data.get("duplicates", []):
            if not isinstance(row, dict) or row.get("kind", "exact") != "exact":
                continue
            regions = clone_regions(ctx, row, names)
            if len(regions) != 2:
                continue
            ident = hashlib.sha256(
                "|".join(f"{span.path}:{span.start_line}:{span.end_line}" for span in regions).encode()
            ).hexdigest()[:16]
            lines = min(span.end_line - span.start_line + 1 for span in regions)
            tokens = row.get("tokens")
            clones[ident] = Clone(
                id=ident,
                instances=regions,
                lines=lines,
                tokens=tokens if isinstance(tokens, int) and tokens >= 0 else None,
            )
            for span in regions:
                dup_lines[span.path].update(range(span.start_line, span.end_line + 1))
        percentages = data.get("statistics", {}).get("total", {})
        fraction = percentages.get("percentage")
        policy_share = max(0.0, min(1.0, fraction / 100)) if isinstance(fraction, (float, int)) else None
        known = loc.code_lines() if loc else {}
        metrics: dict[tuple[str, str], float | int | None] = {
            ("duplicated_line_share", repo_id()): policy_share
        }
        for path, line_numbers in dup_lines.items():
            metrics["duplicated_line_share", file_id(path)] = clone_share(line_numbers, known.get(path, 0))
        if modules:
            by_module = defaultdict(list)
            for path, _ in names.values():
                if mid := modules.assignment.get(file_id(path)):
                    by_module[mid].append(path)
            for mid, paths in by_module.items():
                all_code = sum(known.get(path, 0) for path in paths)
                repeated = sum(len(dup_lines.get(path, set())) for path in paths)
                metrics["duplicated_line_share", mid] = min(repeated / all_code, 1.0) if all_code else None
        ranked = tuple(sorted(clones.values(), key=lambda clone: (-clone.lines, clone.id)))
        builder = ctx.findings.for_step(self)
        for clone in ranked[: params.findings_limit]:
            entities = tuple(file_id(span.path) for span in clone.instances)
            builder.add(
                rule_id="DUP-001",
                entities=entities,
                occurrences=clone.instances,
                anchor=clone.id,
                facts=(
                    self.fact("clone_lines", entities[0], clone.lines, f"{clone.lines} duplizierte Zeilen"),
                ),
            )
        return StepResult(
            artifacts={
                "duplication.clones": CloneIndex(
                    clones=ranked,
                    duplicated_line_share=policy_share,
                    tool_version=version,
                )
            },
            metrics=self.metrics(metrics),
            findings=builder.build(),
        )


class NearParams(StepParams):
    threshold: float = Field(default=0.8, gt=0, le=1)


@register_step
class NearDuplicates(ComplexityStep):
    id = "analyze.near_duplicates"
    scope = Scope.SNAPSHOT
    requires = ("universal.files",)
    optional_requires = ("model.modules",)
    provides = ("duplication.near", "metrics/analyze.near_duplicates")
    Params = NearParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, NearParams)
        universal = ctx.inputs.get("universal.files", UniversalIndex)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        funcs: dict[str, tuple[str, UniversalFunction]] = {}
        signatures: dict[int, dict[str, tuple[int, ...]]] = defaultdict(dict)
        module_counts: dict[str, int] = defaultdict(int)
        for file in universal.files:
            for index, function in enumerate(file.functions):
                if not function.minhash or all(value == MAX_HASH for value in function.minhash):
                    continue
                ident = f"{file.path}:{function.span.start_line}:{index}"
                funcs[ident] = (file.path, function)
                signatures[len(function.minhash)][ident] = function.minhash
                group = partition.assignment.get(file_id(file.path)) if partition else None
                if group is not None:
                    module_counts[group] += 1
        pairs = []
        module_matches: dict[str, int] = defaultdict(int)
        for length, hashes in sorted(signatures.items()):
            width = min(4, length)
            for a, b in lsh_candidates(hashes, length // width, width):
                path_a, fun_a = funcs[a]
                path_b, fun_b = funcs[b]
                if (
                    path_a == path_b
                    and fun_a.span.end_line >= fun_b.span.start_line
                    and fun_b.span.end_line >= fun_a.span.start_line
                ):
                    continue
                similarity = estimate_jaccard(hashes[a], hashes[b])
                if similarity < params.threshold:
                    continue
                pairs.append(
                    NearDuplicatePair(
                        a=ctx.span(path_a, fun_a.span),
                        b=ctx.span(path_b, fun_b.span),
                        a_function=fun_a.name,
                        b_function=fun_b.name,
                        jaccard=similarity,
                    )
                )
                if partition:
                    memberships = {partition.assignment.get(file_id(path)) for path in (path_a, path_b)}
                    for module in memberships - {None}:
                        if module is not None:
                            module_matches[module] += 1
        rate = len(pairs) * 1000 / len(funcs) if funcs else None
        stats = NearDuplicateIndex(
            pairs=tuple(pairs),
            threshold=params.threshold,
            functions_considered=len(funcs),
            rate_per_1000_functions=rate,
        )
        metrics = {("near_duplicate_rate", repo_id()): rate}
        metrics.update(
            {
                ("near_duplicate_rate", module): module_matches[module] * 1000 / count
                for module, count in module_counts.items()
            }
        )
        return StepResult(artifacts={"duplication.near": stats}, metrics=self.metrics(metrics))
