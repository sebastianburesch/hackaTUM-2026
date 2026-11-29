"""BE-23 · LLM layer (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26).

The LLM sits on top of facts: it judges the deterministic top-K findings, names modules, derives the top actions
from the findings and reports its cost. It never computes metrics, never ranks and is fully optional
(``NullLlmClient`` → text blocks, deterministic grouping and previews)."""

from app.pipeline.step import PipelineStep
from app.steps.judge.actions import ActionsViewStep
from app.steps.judge.llm import JudgeLlmStep
from app.steps.judge.module_labels import JudgeModuleLabelsStep
from app.steps.judge.packets import JudgePacketsStep
from app.steps.judge.select import JudgeSelectStep
from app.steps.judge.usage import LlmUsageViewStep
from app.steps.judge.validate import JudgeValidateStep

STEPS: tuple[type[PipelineStep], ...] = (
    JudgeSelectStep,
    JudgePacketsStep,
    JudgeLlmStep,
    JudgeValidateStep,
    JudgeModuleLabelsStep,
    LlmUsageViewStep,
    ActionsViewStep,
)
