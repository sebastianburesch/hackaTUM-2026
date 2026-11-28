"""Data-driven extraction for languages without a precise plugin."""

import hashlib
import posixpath
import re
from collections.abc import Iterable

from app.contracts.plugins import BaseLanguagePlugin, RepoIndex
from app.domain.models.common import LineSpan, Tier
from app.domain.models.parse import ResolutionStatus, ResolvedImport
from app.domain.models.syntax import Capability, ImportRef, SyntaxFile

# Each pattern's first group is the specifier. These cover explicit, literal import declarations.
LANGUAGES = {
    "rust": ("rs", r"(?:pub\s+)?(?:use|mod)\s+([\w:]+)"),
    "c#": ("cs", r"(?:global\s+)?using\s+(?:static\s+)?(?:\w+\s*=\s*)?([\w.]+)\s*;"),
    "c": ("c h", r'#\s*include\s+"([^"]+)"'),
    "c++": ("cc cpp cxx hpp hxx", r'#\s*include\s+"([^"]+)"'),
    "java": ("java", r"import\s+(?:static\s+)?([\w.*]+)"),
    "kotlin": ("kt kts", r"import\s+([\w.*]+)"),
    "scala": ("scala", r"import\s+([\w.*]+)"),
    "swift": ("swift", r"import\s+([\w.]+)"),
    "python": ("py pyi", r"(?:from|import)\s+([\.\w]+)"),
    "go": ("go", r'(?:import\s+)?"([\w./-]+)"$'),
    "ruby": ("rb", r"""require(?:_relative)?\s+['"]([^'"]+)"""),
    "php": ("php", r"""(?:use\s+|(?:require|include)(?:_once)?\s*\(?\s*['"])([\w\\./-]+)"""),
    "lua": ("lua", r"""(?:\w+\s*=\s*)?require\s*\(?\s*['"]([^'"]+)"""),
    "dart": ("dart", r"""(?:import|export|part)\s+['"]([^'"]+)"""),
    "elixir": ("ex exs", r"(?:alias|import|require|use)\s+([\w.]+)"),
    "erlang": ("erl hrl", r"""-(?:import|include)\(['"]?([\w./]+)"""),
    "haskell": ("hs lhs", r"import\s+(?:qualified\s+)?([\w.]+)"),
    "zig": ("zig", r'const\s+\w+\s*=\s*@import\("([^"]+)'),
    "solidity": ("sol", r"""import\s+(?:.*?from\s+)?['"]([^'"]+)"""),
    "groovy": ("groovy", r"import\s+(?:static\s+)?([\w.*]+)"),
    "typescript": ("ts tsx mts cts", r"""(?:import|export)\s+(?:.*?from\s+)?['"]([^'"]+)"""),
    "javascript": ("js jsx mjs cjs", r"""(?:import|export)\s+(?:.*?from\s+)?['"]([^'"]+)"""),
    "ocaml": ("ml mli", r"(?:open|include)\s+([\w.]+)"),
    "fortran": ("f f90 f95", r"use\s+([\w.]+)"),
    "shell": ("sh bash zsh", r"""(?:source|\.)\s+['"]?([\w./-]+)"""),
    "r": ("r", r"""(?:library|require|source)\s*\(['"]?([\w./-]+)"""),
    "julia": ("jl", r"(?:using|import)\s+([.\w]+)"),
    "f#": ("fs fsx", r"open\s+([\w.]+)"),
    "visual basic": ("vb", r"Imports\s+([\w.]+)"),
    "perl": ("pl pm", r"(?:use|require)\s+([\w:]+)"),
}
NAMESPACE = re.compile(r"\s*(?:namespace|package|module)\s+([\w.\\]+)\s*[;{]?")
ASSET = frozenset({".css", ".scss", ".html", ".json", ".svg", ".md", ".png", ".jpg", ".wasm"})


class BroadPlugin(BaseLanguagePlugin):
    tier = Tier.BROAD
    version = "1.0.0"

    def __init__(self, language: str, extensions: str, pattern: str) -> None:
        self.display = language
        self.id = f"broad-{language.replace('#', 'sharp').replace('+', 'p').replace(' ', '-')}"
        self.extensions = frozenset("." + ext for ext in extensions.split())
        self.pattern = re.compile(pattern)

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        package = None
        imports = []
        for lineno, line in enumerate(source.decode(errors="replace").splitlines(), start=1):
            stripped = line.strip()
            if package is None and (namespace := NAMESPACE.match(line)):
                package = namespace[1]
            match = self.pattern.match(stripped)
            if match:
                imports.append(
                    ImportRef(
                        raw=stripped, specifier=match[1], span=LineSpan(start_line=lineno, end_line=lineno)
                    )
                )
        return SyntaxFile(
            path=path,
            blob=hashlib.sha256(source).hexdigest(),
            language=self.display,
            tier=self.tier,
            plugin_id=self.id,
            plugin_version=self.version,
            package=package,
            capabilities=frozenset({Capability.IMPORTS}),
            imports=tuple(imports),
        )

    def resolver(self, index: RepoIndex) -> "BroadResolver":
        return BroadResolver(self, index)


class BroadResolver:
    def __init__(self, plugin: BroadPlugin, index: RepoIndex) -> None:
        self.plugin = plugin
        self.index = index
        self.namespaces: dict[str, list[str]] = {}
        for file in index.syntax_files(plugin.display):
            if file.package:
                self.namespaces.setdefault(file.package, []).append(file.path)

    def targets(self, file: SyntaxFile, specifier: str) -> tuple[str, ...]:
        directory = posixpath.dirname(file.path)
        extensions = sorted(self.plugin.extensions)
        if specifier in self.namespaces:
            return tuple(path for path in self.namespaces[specifier] if path != file.path)
        parts = re.split(r"::|[.\\]", specifier)
        candidates: tuple[str, ...] = (
            posixpath.join(directory, specifier),
            specifier,
            posixpath.join(directory, *parts),
            "/".join(parts),
        )
        if self.plugin.display == "rust":
            root = file.path.split("/src/", 1)[0] + "/src" if "/src/" in file.path else "src"
            prefix = {"crate": root, "self": directory, "super": posixpath.dirname(directory)}
            base = prefix.get(parts[0], directory)
            tail = parts[1:] if parts[0] in prefix else parts
            candidates = tuple(posixpath.join(base, *tail[:n]) for n in range(len(tail), 0, -1)) + candidates
        for path in candidates:
            stem = posixpath.normpath(path)
            if stem == ".." or stem.startswith("../"):
                continue
            for name in [
                stem,
                *(stem + ext for ext in extensions),
                *(f"{stem}/{index}{ext}" for ext in extensions for index in ("index", "mod")),
            ]:
                if (
                    name != file.path
                    and self.index.exists(name)
                    and posixpath.splitext(name)[1].lower() in self.plugin.extensions
                ):
                    return (name,)
        return ()

    def resolve(self, file: SyntaxFile) -> Iterable[ResolvedImport]:
        for ref in file.imports:
            specifier = ref.specifier
            span = self.index.span(file.path, ref.span)
            targets = self.targets(file, specifier)
            if targets:
                for target in targets:
                    yield ResolvedImport(
                        source=file.path,
                        target=target,
                        target_kind="file",
                        span=span,
                        kind="import",
                        status=ResolutionStatus.RESOLVED,
                        method="broad_path",
                        weight=1 / len(targets),
                        language=file.language,
                    )
                continue
            if posixpath.splitext(specifier)[1] in ASSET:
                status = ResolutionStatus.UNRESOLVED_ASSET
            elif specifier.startswith((".", "crate::", "self::", "super::")):
                status = ResolutionStatus.UNRESOLVED_LOCAL
            else:
                status = ResolutionStatus.EXTERNAL
            yield ResolvedImport(
                source=file.path,
                span=span,
                kind="import",
                status=status,
                language=file.language,
                external=specifier if status is ResolutionStatus.EXTERNAL else None,
            )
