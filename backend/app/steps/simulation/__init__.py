"""BE-22 · Simulation & Maßnahmen (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26)."""

from app.pipeline.step import PipelineStep
from app.steps.simulation.steps import ImpactStep, PlanStep, PlanViewStep

STEPS: tuple[type[PipelineStep], ...] = (ImpactStep, PlanStep, PlanViewStep)
