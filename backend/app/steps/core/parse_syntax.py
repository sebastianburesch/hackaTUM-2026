"""``parse.syntax`` (Abschnitt 12.6): for every ``source``/``test`` file pick the plugin with the highest tier,
parse (blob cache), and fall back to tier ``universal``. Contains no language logic."""

from collections import defaultdict
from typing import ClassVar

from pydantic import Field

from app.contracts.artifacts import Key
from app.contracts.stages import Scope, Stage
from app.contracts.steps import REPO_ONLY
from app.domain.models.common import Tier
from app.domain.models.inventory import ANALYZED_CLASSES, FileClass, FileInventory, InventoryFile
from app.domain.models.parse import LocTable, ParseCoverage, TierCoverage
from app.domain.models.syntax import SyntaxFile, SyntaxIndex
from app.pipeline.blobs import parse_with_plugin, universal_syntax_file
from app.pipeline.cache import blob_cache_key
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult


class ParseSyntaxParams(StepParams):
    max_file_bytes: int = Field(default=2 * 1024 * 1024, ge=1)


@register_step
class ParseSyntaxStep(PipelineStep):
    id: ClassVar[str] = "parse.syntax"
    module_id: ClassVar[str] = "backbone"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = (Key.INVENTORY_FILES,)
    optional_requires: ClassVar[tuple[str, ...]] = (Key.METRICS_LOC,)
    provides: ClassVar[tuple[str, ...]] = (Key.SYNTAX_FILES, Key.COVERAGE_PARSE)
    analysis_kinds: ClassVar[frozenset[str]] = REPO_ONLY
    Params = ParseSyntaxParams

    def _read(self, ctx: StepContext, item: InventoryFile, max_bytes: int) -> bytes:
        if ctx.workdir is not None:
            return ctx.read_source(item.path, max_bytes)
        if ctx.git is None:
            raise RuntimeError("neither workdir nor git available")
        return ctx.git.read_blob(item.blob, max_bytes)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ParseSyntaxParams)
        inventory = ctx.inputs.get(Key.INVENTORY_FILES, FileInventory)
        loc = ctx.inputs.maybe(Key.METRICS_LOC, LocTable)
        files: list[SyntaxFile] = []
        failed: list[str] = []
        hits = misses = 0
        for item in inventory.analyzed():
            plugin = ctx.languages.best_for(item.path)
            if plugin is None:
                parsed = universal_syntax_file(item.path, item.blob, item.language)
            else:
                key = blob_cache_key(plugin, item.blob, plugin.parse_variant(item.path))
                cached = ctx.blobs.get(key)
                if cached is not None:
                    hits += 1
                    parsed = SyntaxFile.model_validate_json(cached)
                else:
                    misses += 1
                    try:
                        data = self._read(ctx, item, params.max_file_bytes)
                        parsed = parse_with_plugin(plugin, item.path, data, item.blob)
                    except Exception as exc:  # a plugin bug degrades to tier universal, never aborts
                        ctx.log.warning(
                            "plugin_failed", path=item.path, plugin=plugin.id, error=type(exc).__name__
                        )
                        failed.append(item.path)
                        parsed = universal_syntax_file(item.path, item.blob, item.language)
                    else:
                        ctx.blobs.put(key, plugin.id, parsed.model_dump_json().encode("utf-8"))
            files.append(
                parsed.model_copy(
                    update={
                        "path": item.path,
                        "is_test": item.file_class is FileClass.TEST,
                        "is_generated": parsed.is_generated or item.file_class is FileClass.GENERATED,
                    }
                )
            )

        files.sort(key=lambda f: f.path)
        code_lines = loc.code_lines() if loc is not None else None
        groups: dict[tuple[str, Tier], list[str]] = defaultdict(list)
        for f in files:
            groups[(f.language, f.tier)].append(f.path)
        rows = tuple(
            TierCoverage(
                language=language,
                tier=tier,
                files=len(paths),
                code_lines=sum(code_lines.get(p, 0) for p in paths) if code_lines is not None else None,
            )
            for (language, tier), paths in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1].rank))
        )
        coverage = ParseCoverage(
            rows=rows,
            syntax_error_files=tuple(f.path for f in files if f.has_syntax_errors),
            skipped_too_large=tuple(
                f.path for f in inventory.files if f.too_large and f.file_class in ANALYZED_CLASSES
            ),
            failed_files=tuple(sorted(failed)),
        )
        return StepResult(
            artifacts={Key.SYNTAX_FILES: SyntaxIndex(files=tuple(files)), Key.COVERAGE_PARSE: coverage},
            message=f"blob_cache hits={hits} misses={misses} failed={len(failed)}",
        )
