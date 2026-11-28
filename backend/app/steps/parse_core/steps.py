"""Snapshot producers for per-file LOC, per-function complexity and universal measurements."""

import csv
import hashlib
import io
import json
from collections import defaultdict
from collections.abc import Callable
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TypeVar

from pydantic import BaseModel, Field

from app.contracts.stages import Scope, Stage
from app.contracts.steps import REPO_ONLY
from app.domain.algorithms.similarity import DEFAULT_PERMUTATIONS, DEFAULT_SHINGLE, MinHasher
from app.domain.models.common import CoverageNote, LineSpan
from app.domain.models.inventory import FileInventory, InventoryFile
from app.domain.models.parse import (
    FunctionComplexity,
    FunctionComplexityTable,
    LocEntry,
    LocTable,
    UniversalFile,
    UniversalIndex,
)
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.tools import ToolError, ToolFailed, ToolInvocation, ToolName
from app.steps.parse_core.text import measure_functions, measure_loc, universal

T = TypeVar("T", bound=BaseModel)


class ParseStep(PipelineStep):
    module_id = "be-02"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    version = "1.0.0"
    requires = ("inventory.files",)
    analysis_kinds = REPO_ONLY

    def entries(self, ctx: StepContext) -> tuple[InventoryFile, ...]:
        return ctx.inputs.get("inventory.files", FileInventory).analyzed()

    def reduced(self, reason: str) -> CoverageNote:
        return CoverageNote(step_id=self.id, module_id=self.module_id, status="reduced", reason=reason)


def read_blob(ctx: StepContext, entry: InventoryFile) -> bytes:
    if ctx.git is not None:
        return ctx.git.read_blob(entry.blob, max(entry.size, 1))
    return ctx.read_source(entry.path, max(entry.size, 1))


def materialize(ctx: StepContext, entries: tuple[InventoryFile, ...]) -> dict[str, InventoryFile]:
    directory = ctx.scratch / "sources"
    directory.mkdir(exist_ok=True)
    files = {}
    for number, entry in enumerate(entries):
        suffix = PurePosixPath(entry.path).suffix.lower()
        if not suffix.removeprefix(".").isalnum() or len(suffix) > 20:
            suffix = ".txt"
        name = f"{number}{suffix}"
        (directory / name).write_bytes(read_blob(ctx, entry))
        files[name] = entry
    return files


def output(ctx: StepContext, tool: ToolName, args: tuple[str, ...]) -> bytes:
    result = ctx.tools.run(ToolInvocation(tool=tool, args=args, cwd=ctx.scratch, timeout_s=180))
    if result.exit_code != 0:
        raise ToolFailed(tool, result.exit_code, result.stderr[-1000:])
    return result.stdout


@register_step
class Loc(ParseStep):
    id = "parse.loc"
    provides = ("metrics.loc",)
    tools = (ToolName.SCC,)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        entries = self.entries(ctx)
        version = ctx.tools.version(ToolName.SCC)
        counts: dict[str, LocEntry] = {}
        if version is not None and entries:
            try:
                files = materialize(ctx, entries)
                # SCC upstream README documents --by-file JSON and the Files array.
                data = output(ctx, ToolName.SCC, ("--by-file", "--format", "json", "sources"))
                for language in json.loads(data):
                    for row in language["Files"] or []:
                        name = Path(row["Location"]).name
                        if name in files:
                            entry = files[name]
                            counts[entry.path] = LocEntry(
                                path=entry.path,
                                language=entry.language or "unknown",
                                code=row["Code"],
                                comment=row["Comment"],
                                blank=row["Blank"],
                            )
            except (ToolError, ValueError, KeyError, TypeError):
                counts.clear()
        used_fallback = len(counts) < len(entries)
        rows = tuple(
            counts[entry.path]
            if entry.path in counts
            else measure_loc(
                entry.path,
                entry.language or "unknown",
                read_blob(ctx, entry).decode(errors="replace"),
            )
            for entry in entries
        )
        loc = LocTable(
            files=rows,
            tool="text-estimate"
            if used_fallback and not counts
            else "scc+text-estimate"
            if used_fallback
            else "scc",
            tool_version=version,
        )
        return StepResult(
            artifacts={"metrics.loc": loc},
            coverage=self.reduced("Text-based LOC estimate for files without SCC data")
            if used_fallback
            else None,
        )


def stash(
    ctx: StepContext, namespace: str, key_parts: tuple[str, ...], model: type[T], compute: Callable[[], T]
) -> T:
    key = hashlib.sha256(json.dumps((namespace, key_parts)).encode()).hexdigest()
    result = ctx.blobs.get(key)
    if result is not None:
        return model.model_validate_json(result)
    value = compute()
    ctx.blobs.put(key, namespace, value.model_dump_json().encode())
    return value


def lizard_rows(ctx: StepContext, files: dict[str, InventoryFile]) -> tuple[FunctionComplexity, ...]:
    # Lizard's documented --input_file takes a newline-separated filename list.
    (ctx.scratch / "inputs.txt").write_text("".join(f"sources/{name}\n" for name in files), encoding="utf-8")
    data = output(ctx, ToolName.LIZARD, ("--csv", "--input_file", "inputs.txt"))
    result = []
    for row in csv.reader(io.StringIO(data.decode(errors="replace"))):
        if len(row) < 11 or not row[0].isdigit():
            continue
        entry = files.get(Path(row[6]).name)
        if entry is not None:
            result.append(
                FunctionComplexity(
                    path=entry.path,
                    name=row[7],
                    long_name=row[8],
                    span=LineSpan(start_line=int(row[9]), end_line=int(row[10])),
                    nloc=int(row[0]),
                    ccn=int(row[1]),
                    tokens=int(row[2]),
                    parameters=int(row[3]),
                )
            )
    return tuple(sorted(result, key=lambda row: (row.path, row.span.start_line, row.name)))


@register_step
class Complexity(ParseStep):
    id = "parse.complexity"
    provides = ("complexity.functions",)
    tools = (ToolName.LIZARD,)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        entries = self.entries(ctx)
        version = ctx.tools.version(ToolName.LIZARD)
        if version is not None and entries:
            try:
                rows = self.measure_with_lizard(ctx, entries, version)
                return StepResult(
                    artifacts={
                        "complexity.functions": FunctionComplexityTable(functions=rows, tool_version=version)
                    }
                )
            except (ToolError, ValueError):
                pass

        def estimate(entry: InventoryFile) -> FunctionComplexityTable:
            text = read_blob(ctx, entry).decode(errors="replace")
            rows = measure_functions("blob", entry.language or "unknown", text)
            return FunctionComplexityTable(functions=rows, tool="text-estimate")

        functions = tuple(
            function.model_copy(update={"path": entry.path})
            for entry in entries
            for function in stash(
                ctx,
                self.id,
                (self.version, entry.blob, entry.language or ""),
                FunctionComplexityTable,
                partial(estimate, entry),
            ).functions
        )
        return StepResult(
            artifacts={
                "complexity.functions": FunctionComplexityTable(functions=functions, tool="text-estimate")
            },
            coverage=self.reduced("Approximate AST or text complexity when Lizard is unavailable")
            if entries
            else None,
        )

    def measure_with_lizard(
        self, ctx: StepContext, entries: tuple[InventoryFile, ...], version: str
    ) -> tuple[FunctionComplexity, ...]:
        keys = {
            entry.path: hashlib.sha256(
                json.dumps(
                    (
                        self.id,
                        self.version,
                        version,
                        entry.blob,
                        PurePosixPath(entry.path).suffix.lower(),
                    )
                ).encode()
            ).hexdigest()
            for entry in entries
        }
        results: dict[str, FunctionComplexityTable] = {}
        missing: dict[str, InventoryFile] = {}
        for entry in entries:
            key = keys[entry.path]
            if key in results or key in missing:
                continue
            data = ctx.blobs.get(key)
            if data is None:
                missing[key] = entry
            else:
                results[key] = FunctionComplexityTable.model_validate_json(data)
        if missing:
            by_path: dict[str, list[FunctionComplexity]] = defaultdict(list)
            for row in lizard_rows(ctx, materialize(ctx, tuple(missing.values()))):
                by_path[row.path].append(row.model_copy(update={"path": "blob"}))
            for key, item in missing.items():
                measured = FunctionComplexityTable(functions=tuple(by_path[item.path]), tool_version=version)
                results[key] = measured
                ctx.blobs.put(key, self.id, measured.model_dump_json().encode())
        return tuple(
            row.model_copy(update={"path": entry.path})
            for entry in entries
            for row in results[keys[entry.path]].functions
        )


class UniversalParams(StepParams):
    permutations: int = Field(default=DEFAULT_PERMUTATIONS, ge=1, le=512)
    shingle_size: int = Field(default=DEFAULT_SHINGLE, ge=1, le=32)


@register_step
class Universal(ParseStep):
    id = "parse.universal"
    optional_requires = ("complexity.functions", "syntax.files")
    provides = ("universal.files",)
    Params = UniversalParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, UniversalParams)
        complexity = ctx.inputs.maybe("complexity.functions", FunctionComplexityTable)
        syntax = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        syntax_files = syntax.by_path() if syntax is not None else {}
        spans: dict[str, list[tuple[str, LineSpan]]] = defaultdict(list)
        if complexity is not None:
            for function in complexity.functions:
                spans[function.path].append((function.name, function.span))
        hasher = MinHasher(params.permutations)

        def metrics(entry: InventoryFile, functions: tuple[tuple[str, LineSpan], ...]) -> UniversalFile:
            text = read_blob(ctx, entry).decode(errors="replace")
            language = entry.language or "unknown"
            return universal("blob", language, text, functions, hasher, params.shingle_size)

        files = []
        for entry in self.entries(ctx):
            functions = tuple(spans.get(entry.path, ()))
            if not functions and entry.path in syntax_files:
                functions = tuple((f.name, f.span) for f in syntax_files[entry.path].functions)
            key_parts = (
                self.version,
                entry.blob,
                entry.language or "",
                str(params.permutations),
                str(params.shingle_size),
                json.dumps([(name, span.model_dump()) for name, span in functions], sort_keys=True),
            )
            measured = stash(
                ctx,
                self.id,
                key_parts,
                UniversalFile,
                partial(metrics, entry, functions),
            )
            files.append(measured.model_copy(update={"path": entry.path}))
        return StepResult(
            artifacts={
                "universal.files": UniversalIndex(
                    files=tuple(files),
                    minhash_permutations=params.permutations,
                    shingle_size=params.shingle_size,
                )
            }
        )
