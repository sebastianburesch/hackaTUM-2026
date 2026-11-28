"""Backbone dispatch and consolidation steps (Abschnitt 12.6). No language or domain logic."""

from app.pipeline.step import PipelineStep
from app.steps.core.analyze_findings import AnalyzeFindingsStep
from app.steps.core.metrics_export import MetricsExportStep
from app.steps.core.parse_imports import ParseImportsStep
from app.steps.core.parse_syntax import ParseSyntaxStep

STEPS: tuple[type[PipelineStep], ...] = (
    ParseSyntaxStep,
    ParseImportsStep,
    AnalyzeFindingsStep,
    MetricsExportStep,
)
