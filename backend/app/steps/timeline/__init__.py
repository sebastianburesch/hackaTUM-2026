"""BE-25 · Timeline & Drift (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26)."""

from app.pipeline.step import PipelineStep
from app.steps.timeline.drift import DriftStep
from app.steps.timeline.series import TimelineStep

STEPS: tuple[type[PipelineStep], ...] = (TimelineStep, DriftStep)
