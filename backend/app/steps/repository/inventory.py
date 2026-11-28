"""Classify entries using Git tree metadata, content and repository attributes."""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

import yaml
from pydantic import Field

from app.contracts.stages import Scope
from app.domain.models.inventory import ANALYZED_CLASSES, FileClass, FileInventory, InventoryFile, SourceRole
from app.pipeline.context import MAX_SOURCE_BYTES, StepContext
from app.pipeline.registry import register_step
from app.pipeline.rules import PathPatterns, load_non_production_filter
from app.pipeline.step import StepParams, StepResult
from app.ports.git import GitPort, TreeEntry
from app.steps.repository.history import FILTERS, RepositoryStep, git_for

EXTENSIONS = {
    ext: name
    for name, extensions in {
        "Java": "java",
        "Kotlin": "kt kts",
        "TypeScript": "ts tsx mts cts",
        "JavaScript": "js jsx mjs cjs",
        "Python": "py pyi pyw",
        "Go": "go",
        "Rust": "rs",
        "C": "c h",
        "C++": "cpp cxx cc hpp hxx",
        "C#": "cs",
        "Swift": "swift",
        "PHP": "php",
        "Ruby": "rb",
        "Scala": "scala",
        "Dart": "dart",
        "Lua": "lua",
        "Elixir": "ex exs",
        "Erlang": "erl hrl",
        "Haskell": "hs lhs",
        "Clojure": "clj cljs",
        "Perl": "pl pm",
        "Fortran": "f f77 f90 f95",
        "COBOL": "cob cbl",
        "Shell": "sh bash zsh fish",
        "PowerShell": "ps1",
        "Objective-C": "m mm",
        "Visual Basic": "vb",
        "F#": "fs fsx",
        "R": "r",
        "Julia": "jl",
        "Zig": "zig",
        "Solidity": "sol",
        "SQL": "sql",
        "CSS": "css scss sass less",
        "HTML": "html htm",
        "Vue": "vue",
        "Svelte": "svelte",
        "Protocol Buffers": "proto",
        "Groovy": "groovy",
        "OCaml": "ml mli",
    }.items()
    for ext in extensions.split()
}
DOCS = frozenset({"md", "mdx", "rst", "adoc", "txt", "pdf"})
CONFIG = frozenset({"toml", "yaml", "yml", "json", "json5", "xml", "ini", "cfg", "lock", "properties"})
SPECIAL_CONFIG = frozenset(
    {
        "makefile",
        "gemfile",
        "dockerfile",
        "go.mod",
        "go.sum",
        "requirements.txt",
        "cmakelists.txt",
        ".gitattributes",
        ".gitignore",
        ".editorconfig",
        ".gitmodules",
        ".git-blame-ignore-revs",
        ".mailmap",
    }
)
ASSETS = frozenset({"svg", "png", "jpg", "jpeg", "gif", "ico", "webp", "avif", "mp4", "woff", "woff2", "ttf"})
ATTRS = {
    "linguist-generated": FileClass.GENERATED,
    "linguist-vendored": FileClass.VENDORED,
    "linguist-documentation": FileClass.DOCS,
}


@dataclass(frozen=True)
class Attribute:
    root: str
    pattern: str
    key: str
    value: bool | None

    def matches(self, path: str) -> bool:
        if not path.startswith(self.root):
            return False
        relative = path[len(self.root) :]
        pattern = self.pattern.removeprefix("/")
        if "/" in pattern or self.pattern.startswith("/"):
            return PurePosixPath("/" + relative).match("/" + pattern)
        return PurePosixPath(relative).match(pattern)


def attributes(git: GitPort, entries: list[TreeEntry]) -> list[Attribute]:
    result = []
    for entry in entries:
        if not entry.path.endswith(".gitattributes") or entry.path.rsplit("/", 1)[-1] != ".gitattributes":
            continue
        if entry.is_symlink or entry.is_submodule or entry.size > MAX_SOURCE_BYTES:
            continue
        root = entry.path.removesuffix(".gitattributes")
        for line in git.read_blob(entry.blob, MAX_SOURCE_BYTES).decode(errors="replace").splitlines():
            fields = line.split()
            if not fields or fields[0].startswith(("#", "!")) or fields[0].endswith("/"):
                continue
            for field in fields[1:]:
                key, _, value = field.lstrip("-!").partition("=")
                if key in ATTRS:
                    state = None if field.startswith("!") else not field.startswith("-") and value != "false"
                    result.append(Attribute(root, fields[0], key, state))
    return result


class InventoryParams(StepParams):
    max_file_bytes: int = Field(default=MAX_SOURCE_BYTES, ge=1)


@register_step
class Inventory(RepositoryStep):
    id = "repository.inventory"
    version = "1.0.1"
    scope = Scope.SNAPSHOT
    provides = ("inventory.files",)
    Params = InventoryParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, InventoryParams)
        git = git_for(ctx)
        entries = sorted(git.ls_tree(ctx.commit_sha), key=lambda item: item.path)
        generated = yaml.safe_load((FILTERS / "generated.yaml").read_text())
        vendor = yaml.safe_load((FILTERS / "vendor.yaml").read_text())
        test = yaml.safe_load((FILTERS / "tests.yaml").read_text())
        filters = load_non_production_filter(FILTERS.parent)
        vendored = PathPatterns("vendored", tuple(vendor["patterns"]))
        generated_paths = PathPatterns("generated", tuple(generated["patterns"]))
        tests = PathPatterns("tests", tuple(test["patterns"]))
        attrs = attributes(git, sorted(entries, key=lambda e: (e.path.count("/"), e.path)))
        files = []
        for item in entries:
            path = item.path
            name = PurePosixPath(path).name
            ext = PurePosixPath(path).suffix.lower().removeprefix(".")
            plugin = ctx.languages.best_for(path)
            language = EXTENSIONS.get(ext)
            language = language.lower() if language is not None else None
            if plugin is not None and language is None:
                language = plugin.id
            large = item.size > params.max_file_bytes
            role = None
            flags = {attr.key: attr.value for attr in attrs if attr.matches(path)}
            attr_class = next(((kind, key) for key, kind in ATTRS.items() if flags.get(key)), None)
            if item.is_submodule or item.is_symlink:
                category, reason = FileClass.ASSET, "gitlink" if item.is_submodule else "symlink"
            elif attr_class:
                category, reason = attr_class
            elif vendored.matches(path) and flags.get("linguist-vendored") is not False:
                category, reason = FileClass.VENDORED, "vendor-path"
            elif generated_paths.matches(path) and flags.get("linguist-generated") is not False:
                category, reason = FileClass.GENERATED, "generated-path"
            elif name.lower() in SPECIAL_CONFIG or name.startswith("Dockerfile") or ext in CONFIG:
                category, reason = FileClass.CONFIG, "config-path"
            elif ext in DOCS:
                category, reason = FileClass.DOCS, "documentation-extension"
            elif ext in ASSETS:
                category, reason = FileClass.ASSET, "asset-extension"
            else:
                payload = b"" if large else git.read_blob(item.blob, params.max_file_bytes)
                category, reason = self.classify_content(
                    payload, language, generated, flags.get("linguist-generated") is not False
                )
                if category == FileClass.SOURCE:
                    if tests.matches(path) or filters.test.matches(path):
                        category, reason = FileClass.TEST, "test-path"
                    elif filters.tooling.matches(path):
                        role = SourceRole.TOOLING
                    elif filters.example.matches(path):
                        role = SourceRole.EXAMPLE
                    else:
                        role = SourceRole.PRODUCTION
            files.append(
                InventoryFile(
                    path=path,
                    blob=item.blob,
                    size=max(item.size, 0),
                    language=language,
                    file_class=category,
                    tier=ctx.languages.tier_for(path) if category in ANALYZED_CLASSES else None,
                    role=role,
                    too_large=large,
                    reasons=(reason,),
                )
            )
        return StepResult(artifacts={"inventory.files": FileInventory(files=tuple(files))})

    @staticmethod
    def classify_content(
        payload: bytes, language: str | None, generated: dict[str, object], detect_generated: bool
    ) -> tuple[FileClass, str]:
        if b"\0" in payload[:8000]:
            return FileClass.BINARY, "nul-byte"
        if detect_generated and language:
            text = payload.decode("utf-8", errors="replace")
            markers = generated["markers"]
            limits = generated["minified"]
            assert isinstance(markers, list)
            assert isinstance(limits, dict)
            header = "\n".join(text.splitlines()[:10]).casefold()
            for marker in markers:
                if (
                    re.search(marker, header, re.IGNORECASE | re.MULTILINE)
                    if marker.startswith("^")
                    else marker.casefold() in header
                ):
                    return FileClass.GENERATED, f"marker:{marker}"
            # Limit minification detection to scripts and styles, where the rule is meaningful.
            if language in {"javascript", "typescript", "css"}:
                lengths = [len(line) for line in text.splitlines() if line.strip()]
                if lengths and (
                    sum(lengths) / len(lengths) > limits["average_line_length"]
                    or sum(n > limits["max_line_length"] for n in lengths) > 1
                ):
                    return FileClass.GENERATED, "minified"
        if language:
            return FileClass.SOURCE, "source-extension"
        return FileClass.ASSET, "unrecognized-extension"
