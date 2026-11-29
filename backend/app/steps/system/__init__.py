"""BE-27 · System (Multi-Repo) (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26)."""

from app.pipeline.step import PipelineStep
from app.steps.system.analyze import AnalyzeSystemStep, SystemViewStep
from app.steps.system.link import SystemLinkStep
from app.steps.system.merge import SystemMergeStep

STEPS: tuple[type[PipelineStep], ...] = (SystemMergeStep, SystemLinkStep, AnalyzeSystemStep, SystemViewStep)
