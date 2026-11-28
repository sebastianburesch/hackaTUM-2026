"""BE-24 · Explain & Report (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26)."""

from app.pipeline.step import PipelineStep
from app.steps.explain.narrative import NarrativeStep
from app.steps.explain.rank import RankStep
from app.steps.explain.report import ReportStep
from app.steps.explain.views import (
    DimensionViewsStep,
    FindingsIndexViewStep,
    MethodologyViewStep,
    OverviewViewStep,
)

STEPS: tuple[type[PipelineStep], ...] = (
    RankStep,
    NarrativeStep,
    ReportStep,
    OverviewViewStep,
    FindingsIndexViewStep,
    DimensionViewsStep,
    MethodologyViewStep,
)
