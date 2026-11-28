"""BE-04 · Sprache TypeScript/JavaScript (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 23).

Owned by the module. Fill ``STEPS`` with your ``@register_step`` classes; until then the backbone runs
fixture stubs with the declarations from ``app/contracts/steps.py``."""

from app.contracts.plugins import LanguagePlugin
from app.pipeline.step import PipelineStep

STEPS: tuple[type[PipelineStep], ...] = ()
LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...] = ()
