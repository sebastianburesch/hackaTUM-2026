"""BE-20 · Visualisierung (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24)."""

from app.pipeline.step import PipelineStep
from app.steps.visualize.steps import FileGraphStep, ImagesStep, LayoutStep, TreemapStep

STEPS: tuple[type[PipelineStep], ...] = (LayoutStep, TreemapStep, FileGraphStep, ImagesStep)
