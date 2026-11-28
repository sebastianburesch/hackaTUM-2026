"""``explain.metrics_export`` (Abschnitt 12.6): all ``metrics/*`` as one Parquet file
``node × metric × value × pct`` for the in-browser SQL console (FE-16) [POC: ``metrics.parquet``].

Percentiles are computed per metric and entity level (repo-internal) with the shared percentile rank."""

import io
from collections import defaultdict
from typing import ClassVar

import pyarrow as pa
import pyarrow.parquet as pq

from app.contracts.artifacts import Key
from app.contracts.stages import Scope, Stage
from app.domain.algorithms.stats import percentile_ranks
from app.domain.ids import entity_kind_prefix
from app.domain.models.common import BinaryArtifact
from app.domain.models.metrics import MetricTable
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult

PARQUET_MEDIA_TYPE = "application/vnd.apache.parquet"

SCHEMA = pa.schema(
    [
        ("node", pa.string()),
        ("level", pa.string()),
        ("metric", pa.string()),
        ("value", pa.float64()),
        ("pct", pa.float64()),
        ("step", pa.string()),
    ]
)


@register_step
class MetricsExportStep(PipelineStep):
    id: ClassVar[str] = "explain.metrics_export"
    module_id: ClassVar[str] = "backbone"
    stage = Stage.EXPLAIN
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    optional_requires: ClassVar[tuple[str, ...]] = ("metrics/*",)
    provides: ClassVar[tuple[str, ...]] = (Key.EXPORT_METRICS_PARQUET,)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        rows: list[tuple[str, str, str, float | None, str]] = []
        for key in ctx.inputs.keys("metrics/*"):
            table = ctx.inputs.get(key, MetricTable)
            for row in table.rows:
                rows.append(
                    (
                        row.entity_id,
                        entity_kind_prefix(row.entity_id),
                        row.metric_id,
                        row.value,
                        table.step_id,
                    )
                )
        rows.sort(key=lambda r: (r[2], r[1], r[0], r[4]))

        groups: dict[tuple[str, str], list[int]] = defaultdict(list)
        for i, (_node, level, metric, value, _step) in enumerate(rows):
            if value is not None:
                groups[(metric, level)].append(i)
        pct: dict[int, float] = {}
        for indices in groups.values():
            values = [rows[i][3] for i in indices]
            for i, rank in zip(indices, percentile_ranks([v for v in values if v is not None]), strict=True):
                pct[i] = rank

        table = pa.table(
            {
                "node": [r[0] for r in rows],
                "level": [r[1] for r in rows],
                "metric": [r[2] for r in rows],
                "value": [r[3] for r in rows],
                "pct": [pct.get(i) for i in range(len(rows))],
                "step": [r[4] for r in rows],
            },
            schema=SCHEMA,
        )
        sink = io.BytesIO()
        pq.write_table(table, sink, compression="zstd", use_dictionary=True, write_statistics=False)
        return StepResult(
            artifacts={
                Key.EXPORT_METRICS_PARQUET: BinaryArtifact(
                    media_type=PARQUET_MEDIA_TYPE, data=sink.getvalue()
                )
            },
            message=f"rows={len(rows)}",
        )
