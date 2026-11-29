"""BE-15 · Wissen & Team (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 24)."""

from app.pipeline.step import PipelineStep
from app.steps.knowledge.conway import ConwayStep
from app.steps.knowledge.many_cooks import ManyCooksStep
from app.steps.knowledge.ownership import OwnershipModelStep, OwnershipStep
from app.steps.knowledge.view import TeamViewStep

STEPS: tuple[type[PipelineStep], ...] = (
    OwnershipModelStep,
    OwnershipStep,
    ConwayStep,
    ManyCooksStep,
    TeamViewStep,
)
