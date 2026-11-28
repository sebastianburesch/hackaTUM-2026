"""BE-04 precise TypeScript and JavaScript analysis."""

from pathlib import PurePosixPath

from app.contracts.plugins import BaseLanguagePlugin, LanguagePlugin, RepoIndex
from app.domain.models.common import Layer, Tier
from app.domain.models.syntax import SyntaxFile
from app.pipeline.step import PipelineStep
from app.steps.lang_typescript.resolver import EXTENSIONS, TypeScriptResolver
from app.steps.lang_typescript.syntax import extract


class TypeScriptPlugin(BaseLanguagePlugin):
    id = "typescript"
    display = "TypeScript / JavaScript"
    version = "1.0.0"
    grammar_version = "tree-sitter-language-pack/0.13.0"
    extensions = frozenset(EXTENSIONS)
    tier = Tier.PRECISE

    def parse_variant(self, path: str) -> str:
        variant = "js-tsx"
        if path.endswith((".vue", ".svelte")):
            variant = "script"
        elif path.endswith(".d.ts"):
            variant = "ts-declaration"
        elif path.endswith((".ts", ".cts", ".mts")):
            variant = "ts"
        elif path.endswith(".tsx"):
            variant = "ts-tsx"
        parts = path.split("/")
        if parts[-1] in {"route.ts", "route.js"} and "app" in parts:
            root = parts.index("app")
            route = [part for part in parts[root + 1 : -1] if not part.startswith(("(", "@"))]
            if route[:1] == ["api"]:
                variant += ":/" + "/".join(route)
        return variant

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        return extract(path, source, self.version, self.parse_variant(path))

    def resolver(self, index: RepoIndex) -> TypeScriptResolver:
        return TypeScriptResolver(index)

    def module_key(self, path: str, parsed: SyntaxFile) -> tuple[str, ...] | None:
        parts = path.split("/")[:-1]
        if "app" in parts:
            feature_index = parts.index("app") + 1
            if feature_index < len(parts):
                return tuple(parts[: feature_index + 1])
        return tuple(parts) or None

    def layer_hint(self, path: str, parsed: SyntaxFile) -> Layer | None:
        file = PurePosixPath(path)
        if file.stem.endswith((".component", ".page", ".controller")) or {"pages", "components"} & set(
            file.parts
        ):
            return Layer.PRESENTATION
        if file.stem.endswith(".service"):
            return Layer.APPLICATION
        if file.stem.endswith((".repository", ".store")):
            return Layer.PERSISTENCE
        if file.stem.endswith((".model", ".entity")):
            return Layer.DOMAIN
        return None

    def test_framework(self, parsed: SyntaxFile) -> str | None:
        markers = {"vitest": "vitest", "@jest/globals": "jest", "@playwright/test": "playwright"}
        return next((markers[ref.specifier] for ref in parsed.imports if ref.specifier in markers), None)


STEPS: tuple[type[PipelineStep], ...] = ()
LANGUAGE_PLUGINS: tuple[LanguagePlugin, ...] = (TypeScriptPlugin(),)
