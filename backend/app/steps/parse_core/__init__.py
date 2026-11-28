"""BE-02 universal measurements and broad language plugins."""

from app.contracts.plugins import LanguagePlugin
from app.pipeline.step import PipelineStep
from app.steps.parse_core.broad import LANGUAGES, BroadPlugin
from app.steps.parse_core.steps import Complexity, Loc, Universal

STEPS: tuple[type[PipelineStep], ...] = (Loc, Complexity, Universal)
LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...] = tuple(
    BroadPlugin(language, extensions, pattern)
    for language, (extensions, pattern) in sorted(LANGUAGES.items())
)
