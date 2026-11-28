"""BE-07 Kotlin syntax and shared JVM dependency resolution."""

from pathlib import PurePosixPath

from app.contracts.plugins import BaseLanguagePlugin, LanguagePlugin, RepoIndex
from app.domain.models.common import Layer, Tier
from app.domain.models.syntax import SyntaxFile
from app.pipeline.step import PipelineStep
from app.steps.lang_kotlin.resolver import KotlinResolver, root_for
from app.steps.lang_kotlin.syntax import extract


class KotlinPlugin(BaseLanguagePlugin):
    id = "kotlin"
    display = "Kotlin"
    version = "1.0.0"
    grammar_version = "tree-sitter-language-pack/0.13.0"
    extensions = frozenset({".kt", ".kts"})
    tier = Tier.PRECISE
    separator = "."

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        return extract(path, source, self.version)

    def resolver(self, index: RepoIndex) -> KotlinResolver:
        return KotlinResolver(index)

    def source_roots(self, index: RepoIndex) -> tuple[str, ...]:
        return tuple(
            sorted({root for file in index.syntax_files("kotlin") if (root := root_for(file)) is not None})
        )

    def module_key(self, path: str, parsed: SyntaxFile) -> tuple[str, ...] | None:
        return tuple(parsed.package.split(".")) if parsed.package else super().module_key(path, parsed)

    def layer_hint(self, path: str, parsed: SyntaxFile) -> Layer | None:
        name = PurePosixPath(path).stem
        if name.endswith(("Controller", "Resource", "Endpoint")):
            return Layer.PRESENTATION
        if name.endswith(("Service", "UseCase")):
            return Layer.APPLICATION
        if name.endswith(("Repository", "Dao")):
            return Layer.PERSISTENCE
        if name.endswith("Entity") or any("Entity" in decl.annotations for decl in parsed.types):
            return Layer.DOMAIN
        return None


STEPS: tuple[type[PipelineStep], ...] = ()
LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...] = (KotlinPlugin(),)
