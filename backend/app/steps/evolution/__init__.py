"""BE-14 · Evolution (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24)."""

from app.pipeline.step import PipelineStep
from app.steps.evolution.cochange import CoChangeStep
from app.steps.evolution.coupling import ChangeCouplingStep
from app.steps.evolution.hotspots import CalibrationStep, HotspotsStep, HotspotsViewStep
from app.steps.evolution.process import ChangeAmplificationStep, ChangeEntropyStep, ProcessStep, ReworkStep
from app.steps.evolution.survival import SurvivalStep
from app.steps.evolution.szz import SzzStep

STEPS: tuple[type[PipelineStep], ...] = (
    CoChangeStep,
    HotspotsStep,
    CalibrationStep,
    ChangeCouplingStep,
    ChangeAmplificationStep,
    ChangeEntropyStep,
    SzzStep,
    SurvivalStep,
    ReworkStep,
    ProcessStep,
    HotspotsViewStep,
)
