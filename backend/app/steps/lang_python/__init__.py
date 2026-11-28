"""BE-05 precise Python syntax and imports."""

from pathlib import PurePosixPath

from app.contracts.plugins import BaseLanguagePlugin, LanguagePlugin, RepoIndex
from app.domain.models.common import Layer, Tier
from app.domain.models.syntax import SyntaxFile
from app.pipeline.step import PipelineStep
from app.steps.lang_python.resolver import PythonResolver
from app.steps.lang_python.syntax import extract


class PythonPlugin(BaseLanguagePlugin):
    id = "python"
    display = "Python"
    version = "1.0.0"
    grammar_version = "cpython-3.12-ast"
    extensions = frozenset({".py", ".pyi", ".pyw"})
    tier = Tier.PRECISE
    separator = "."

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        return extract(path, source, self.version)

    def resolver(self, index: RepoIndex) -> PythonResolver:
        return PythonResolver(index)

    def source_roots(self, index: RepoIndex) -> tuple[str, ...]:
        return tuple(root for root in PythonResolver(index).roots if not root or index.is_dir(root))

    def layer_hint(self, path: str, parsed: SyntaxFile) -> Layer | None:
        loc = PurePosixPath(path)
        if loc.stem in {"views", "urls", "routers"} or {"api", "routers", "views"} & set(loc.parts):
            return Layer.PRESENTATION
        if "services" in loc.parts or loc.stem == "services":
            return Layer.APPLICATION
        if {"repositories", "repository"} & set(loc.parts):
            return Layer.PERSISTENCE
        if loc.stem == "models":
            return Layer.DOMAIN
        return None

    def test_framework(self, parsed: SyntaxFile) -> str | None:
        return next(
            (ref.specifier for ref in parsed.imports if ref.specifier in {"pytest", "unittest"}), None
        )


STEPS: tuple[type[PipelineStep], ...] = ()
LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...] = (PythonPlugin(),)
