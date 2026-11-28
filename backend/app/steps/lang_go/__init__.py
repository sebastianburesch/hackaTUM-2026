"""BE-06 precise Go syntax and package-level import resolution."""

from app.contracts.plugins import BaseLanguagePlugin, LanguagePlugin, RepoIndex
from app.domain.models.common import Layer, Tier
from app.domain.models.syntax import SyntaxFile
from app.pipeline.step import PipelineStep
from app.steps.lang_go.resolver import GoResolver
from app.steps.lang_go.syntax import extract


class GoPlugin(BaseLanguagePlugin):
    id = "go"
    display = "Go"
    version = "1.0.0"
    grammar_version = "tree-sitter-language-pack/0.13.0"
    extensions = frozenset({".go"})
    tier = Tier.PRECISE

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        return extract(path, source, self.version)

    def resolver(self, index: RepoIndex) -> GoResolver:
        return GoResolver(index)

    def source_roots(self, index: RepoIndex) -> tuple[str, ...]:
        return tuple(sorted({root for _, root in GoResolver(index).modules}))

    def layer_hint(self, path: str, parsed: SyntaxFile) -> Layer | None:
        parts = set(path.split("/")[:-1])
        if {"api", "http", "handlers"} & parts:
            return Layer.PRESENTATION
        if {"domain", "model"} & parts:
            return Layer.DOMAIN
        if {"repositories", "persistence"} & parts:
            return Layer.PERSISTENCE
        return None

    def test_framework(self, parsed: SyntaxFile) -> str | None:
        return "testing" if any(ref.specifier == "testing" for ref in parsed.imports) else None


STEPS: tuple[type[PipelineStep], ...] = ()
LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...] = (GoPlugin(),)
