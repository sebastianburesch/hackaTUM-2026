"""BE-03 precise Java syntax and dependency extraction."""

from pathlib import PurePosixPath

from app.contracts.plugins import BaseLanguagePlugin, LanguagePlugin, RepoIndex
from app.domain.models.common import Layer, Tier
from app.domain.models.syntax import SyntaxFile
from app.pipeline.step import PipelineStep
from app.steps.lang_java.resolver import JavaResolver, source_root
from app.steps.lang_java.syntax import extract


class JavaPlugin(BaseLanguagePlugin):
    id = "java"
    display = "Java"
    version = "1.0.0"
    grammar_version = "tree-sitter-language-pack/0.13.0"
    extensions = frozenset({".java"})
    tier = Tier.PRECISE
    separator = "."

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        return extract(path, source, self.version)

    def resolver(self, index: RepoIndex) -> JavaResolver:
        return JavaResolver(index)

    def source_roots(self, index: RepoIndex) -> tuple[str, ...]:
        return tuple(
            sorted({root for file in index.syntax_files("java") if (root := source_root(file)) is not None})
        )

    def module_key(self, path: str, parsed: SyntaxFile) -> tuple[str, ...] | None:
        if parsed.package:
            return tuple(parsed.package.split("."))
        return super().module_key(path, parsed)

    def layer_hint(self, path: str, parsed: SyntaxFile) -> Layer | None:
        name = PurePosixPath(path).stem
        if name.endswith(("Controller", "Resource", "Endpoint")):
            return Layer.PRESENTATION
        if name.endswith(("Service", "UseCase")):
            return Layer.APPLICATION
        if name.endswith(("Repository", "Dao")):
            return Layer.PERSISTENCE
        if name.endswith("Entity") or any("Entity" in t.annotations for t in parsed.types):
            return Layer.DOMAIN
        return None

    def test_framework(self, parsed: SyntaxFile) -> str | None:
        if any(ref.specifier.startswith(("org.junit.", "junit.")) for ref in parsed.imports):
            return "junit"
        if any(ref.specifier.startswith("org.testng.") for ref in parsed.imports):
            return "testng"
        return None


STEPS: tuple[type[PipelineStep], ...] = ()
LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...] = (JavaPlugin(),)
