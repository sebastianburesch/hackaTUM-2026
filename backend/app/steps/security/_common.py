"""Shared helpers of the BE-18 steps (base class, facts, coverage notes, metric tables)."""

from pathlib import Path

from app.domain.models.common import CoverageNote, Severity, SourceRef
from app.domain.models.facts import Fact
from app.domain.models.metrics import MetricRow, MetricTable
from app.pipeline.step import PipelineStep

RULES_DIR = Path(__file__).resolve().parents[3] / "rules" / "security"
"""``backend/rules/security`` – curated data files of BE-18 (and, in the worker image, the opengrep rule pack)."""


def severity_band(cvss: float | None, label: str | None = None) -> Severity:
    """[MVP: ``_severity``] CVSS bands ≥ 9 critical, ≥ 7 high, ≥ 4 medium, else low. Without a score the advisory's
    own label decides (GHSA ``MODERATE`` = medium); without any information: medium (conservative, documented)."""
    if cvss is not None:
        if cvss >= 9:
            return Severity.CRITICAL
        if cvss >= 7:
            return Severity.HIGH
        if cvss >= 4:
            return Severity.MEDIUM
        return Severity.LOW
    named = (label or "").strip().lower()
    return {
        "critical": Severity.CRITICAL,
        "high": Severity.HIGH,
        "moderate": Severity.MEDIUM,
        "medium": Severity.MEDIUM,
        "low": Severity.LOW,
    }.get(named, Severity.MEDIUM)


class SecurityStep(PipelineStep):
    module_id = "be-18"
    version = "1.0.0"

    def fact(self, metric: str, entity: str, value: float | int | str, label: str) -> Fact:
        return Fact.make(
            metric,
            entity,
            value,
            label,
            SourceRef(step_id=self.id, step_version=self.version, module_id=self.module_id),
        )

    def note(self, reason: str, status: str = "reduced", **details: str | int | float | bool) -> CoverageNote:
        return CoverageNote(
            step_id=self.id,
            module_id=self.module_id,
            status=status,  # type: ignore[arg-type]
            reason=reason,
            details=dict(details),
        )

    def metrics(self, values: dict[tuple[str, str], float | int | None]) -> MetricTable:
        return MetricTable(
            step_id=self.id,
            rows=tuple(
                MetricRow(
                    metric_id=metric,
                    entity_id=entity,
                    value=None if value is None else round(float(value), 6),
                )
                for (metric, entity), value in sorted(values.items())
            ),
        )
