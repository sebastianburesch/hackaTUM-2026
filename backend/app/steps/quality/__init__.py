"""BE-16 · Qualität & Pflege (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24)."""

from app.pipeline.step import PipelineStep
from app.steps.quality.curated import CuratedRulesStep
from app.steps.quality.dead_code import DeadCodeStep
from app.steps.quality.lint import LINT_STEPS, LintSummaryStep
from app.steps.quality.standard import CodingStandardStep
from app.steps.quality.style import StyleConsistencyStep
from app.steps.quality.views import CareViewStep, QualityLintViewStep

STEPS: tuple[type[PipelineStep], ...] = (
    *LINT_STEPS,
    LintSummaryStep,
    CuratedRulesStep,
    CodingStandardStep,
    StyleConsistencyStep,
    DeadCodeStep,
    QualityLintViewStep,
    CareViewStep,
)
