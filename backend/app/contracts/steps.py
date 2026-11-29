"""Transitional read-only view of the registered step classes for layers that may not import ``app.steps``.

The step classes (``app/steps/**``) are the single source of truth for every step's id, module, stage,
scope, inputs, outputs and analysis kinds. ``STEP_SPECS`` / ``STEP_SPEC_BY_ID`` are kept only for the
remaining consumers below the step layer (``app.comparison``, ``app.api.routers.analyses``,
``app.worker.handlers.common``); they are resolved lazily on first access and are the step classes
themselves. New code should take the step list from ``app.steps.all_steps()`` or the ``StepRegistry``.
"""

import importlib
from functools import cache
from typing import Any


@cache
def _steps() -> tuple[Any, ...]:
    # dynamic import: contracts sit below the step layer, so the dependency must not be static
    return tuple(importlib.import_module("app.steps").all_steps())


def __getattr__(name: str) -> Any:
    if name == "STEP_SPECS":
        return _steps()
    if name == "STEP_SPEC_BY_ID":
        return {cls.id: cls for cls in _steps()}
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
