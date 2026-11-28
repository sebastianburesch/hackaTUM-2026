"""BE-17 · Tests (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24)."""

from app.pipeline.step import PipelineStep
from app.steps.testing.analysis import AnalyzeTestsStep
from app.steps.testing.coverage import CoverageImportStep
from app.steps.testing.inventory import ParseTestsStep
from app.steps.testing.view import QualityTestsViewStep

STEPS: tuple[type[PipelineStep], ...] = (
    ParseTestsStep,
    AnalyzeTestsStep,
    CoverageImportStep,
    QualityTestsViewStep,
)
