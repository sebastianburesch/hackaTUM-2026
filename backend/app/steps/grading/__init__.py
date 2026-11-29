"""BE-21 · Bewertung (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26)."""

from app.pipeline.step import PipelineStep
from app.steps.grading.scores import ScoresStep

STEPS: tuple[type[PipelineStep], ...] = (ScoresStep,)
