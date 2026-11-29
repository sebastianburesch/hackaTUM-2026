"""BE-22 · Simulation of the expected finding impact (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26)."""

from app.pipeline.step import PipelineStep
from app.steps.simulation.steps import ImpactStep

STEPS: tuple[type[PipelineStep], ...] = (ImpactStep,)
