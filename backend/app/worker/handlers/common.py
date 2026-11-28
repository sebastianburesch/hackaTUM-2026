"""Helpers shared by the backbone job handlers."""

from typing import Any

from app.contracts.steps import STEP_SPECS
from app.pipeline.config import PipelineConfig
from app.ports.services import ProgressEvent, ProgressEventType


def enabled_steps(config: PipelineConfig) -> dict[str, bool]:
    return {spec.id: config.step_enabled(spec.id, spec.enabled_by_default) for spec in STEP_SPECS}


def event(analysis_id: str, name: ProgressEventType, data: dict[str, Any]) -> ProgressEvent:
    return ProgressEvent(analysis_id=analysis_id, event=name, data=dict(data))
