"""BE-20 · Visualisierung (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24)."""

from app.pipeline.step import PipelineStep
from app.steps.visualize.steps import DsmStep, FileGraphStep, ImagesStep, LayoutStep, TreemapStep

STEPS: tuple[type[PipelineStep], ...] = (LayoutStep, DsmStep, TreemapStep, FileGraphStep, ImagesStep)
