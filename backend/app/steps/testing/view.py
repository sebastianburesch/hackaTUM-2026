"""``explain.view.quality_tests`` (BE-17, FE-05). Static test referencing is never called "Coverage" (2.5): the word
appears only together with imported data, with source and commit."""

from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.models.graph import ModulePartition
from app.domain.models.history import CommitLog
from app.domain.models.metrics import MetricTable
from app.domain.models.testing import TestSummary
from app.domain.models.views import EntityRow, QualityTestsView
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.testing.coverage import SOURCE, candidate_commits

NO_IMPORT_NOTE = (
    "Keine importierten Messdaten aus Testläufen. Gezeigt wird die statisch geschätzte Testreferenzierung: welche "
    "Produktivdateien Tests direkt oder über zwei Importe referenzieren – kein Maß dafür, welcher Code beim Testen "
    "tatsächlich ausgeführt wird."
)


class TestsViewParams(StepParams):
    __test__ = False  # not a pytest test class

    max_rows: int = Field(default=100, ge=1)


@register_step
class QualityTestsViewStep(PipelineStep):
    id: ClassVar[str] = "explain.view.quality_tests"
    module_id: ClassVar[str] = "be-17"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("tests.summary",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "metrics/analyze.coverage_import",
        "history.commits",
        "model.modules",
    )
    provides: ClassVar[tuple[str, ...]] = ("view.quality.tests",)
    Params: ClassVar[type[StepParams]] = TestsViewParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, TestsViewParams)
        summary = ctx.inputs.get("tests.summary", TestSummary)
        imported = ctx.inputs.maybe("metrics/analyze.coverage_import", MetricTable)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        names = {m.id: m.name for m in partition.modules} if partition is not None else {}
        line_rate = imported.repo_value("imported_line_rate") if imported is not None else None
        source = None
        note = NO_IMPORT_NOTE
        if line_rate is not None and imported is not None:
            behind = int(imported.repo_value("imported_commits_behind") or 0)
            log = ctx.inputs.maybe("history.commits", CommitLog)
            shas = candidate_commits(log, ctx.analysis.head_sha, behind)
            sha = shas[behind] if behind < len(shas) else None
            commit = f"Commit {sha[:12]}" if sha else "unbekannter Commit"
            distance = (
                "analysierter Commit" if behind == 0 else f"{behind} Commits vor dem analysierten Stand"
            )
            source = f"{SOURCE} ({commit}, {distance})"
            note = (
                f"Importierte Line Coverage aus {SOURCE} ({commit}, {distance}); zusätzlich die statisch geschätzte "
                "Testreferenzierung."
            )
        modules = sorted(
            (m for m in summary.modules if m.production_lines > 0),
            key=lambda m: (
                m.static_reference_share if m.static_reference_share is not None else 2.0,
                m.module_id,
            ),
        )[: params.max_rows]
        view = QualityTestsView(
            test_ratio=summary.test_ratio,
            coevolution=summary.coevolution,
            static_reference_share=summary.static_reference_share,
            static_reference_2hop_share=summary.static_reference_2hop_share,
            modules=tuple(
                EntityRow(
                    entity_id=m.module_id,
                    label=names.get(m.module_id, m.module_id.removeprefix("module:")),
                    values={
                        "test_ratio": m.test_ratio,
                        "static_reference_share": m.static_reference_share,
                        "production_lines": float(m.production_lines),
                        "test_lines": float(m.test_lines),
                    },
                )
                for m in modules
            ),
            imported_coverage_source=source,
            imported_coverage_line_rate=line_rate,
            no_coverage_note=note,
        )
        return StepResult(artifacts={"view.quality.tests": view})
