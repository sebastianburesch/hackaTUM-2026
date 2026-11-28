"""Resolution of TypeScript modules from read-only project and package metadata."""

import posixpath
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import json5

from app.contracts.plugins import RepoIndex
from app.domain.models.parse import ResolutionStatus, ResolvedImport, ResolveKind
from app.domain.models.syntax import SyntaxFile

EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")
COMPILED = {".js": (".ts", ".tsx", ".d.ts"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
ASSETS = frozenset(
    {".css", ".scss", ".sass", ".less", ".html", ".json", ".svg", ".png", ".jpg", ".md", ".wasm"}
)


def as_object(text: str | None) -> dict[str, Any]:
    if text is None:
        return {}
    try:
        data = json5.loads(text)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def inside(path: str) -> bool:
    return path != ".." and not path.startswith(("../", "/"))


def package_parts(spec: str) -> tuple[str, str]:
    parts = spec.split("/")
    cut = 2 if spec.startswith("@") else 1
    return "/".join(parts[:cut]), "/".join(parts[cut:])


@dataclass(frozen=True)
class CompilerOptions:
    base: str | None = None
    alias_base: str = ""
    aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)


class TypeScriptResolver:
    def __init__(self, index: RepoIndex) -> None:
        self.index = index
        self.configs: dict[str, CompilerOptions] = {}
        self.packages: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        for path in index.paths:
            if posixpath.basename(path) != "package.json":
                continue
            model = as_object(index.read_text(path))
            name = model.get("name")
            if isinstance(name, str) and name and "node_modules" not in path.split("/"):
                self.packages.setdefault(name, []).append((posixpath.dirname(path), model))

    def read_options(self, path: str, seen: frozenset[str] = frozenset()) -> CompilerOptions:
        if path in seen or len(seen) >= 32:
            return CompilerOptions()
        if path in self.configs:
            return self.configs[path]
        root = posixpath.dirname(path)
        raw = as_object(self.index.read_text(path))
        parent = raw.get("extends")
        defaults = CompilerOptions()
        if isinstance(parent, str) and parent.startswith("."):
            inherited = posixpath.normpath(posixpath.join(root, parent))
            if not inherited.endswith(".json"):
                inherited += ".json"
            if inside(inherited):
                defaults = self.read_options(inherited, seen | {path})
        options = raw.get("compilerOptions")
        if not isinstance(options, dict):
            return defaults
        base = options.get("baseUrl")
        base_url = posixpath.normpath(posixpath.join(root, base)) if isinstance(base, str) else defaults.base
        paths = options.get("paths")
        if isinstance(paths, dict):
            aliases = {
                pattern: tuple(candidate for candidate in targets if isinstance(candidate, str))
                for pattern, targets in paths.items()
                if isinstance(pattern, str) and isinstance(targets, list)
            }
            value = CompilerOptions(base_url, base_url or root, aliases)
        else:
            value = CompilerOptions(base_url, defaults.alias_base, defaults.aliases)
        self.configs[path] = value
        return value

    def options_for(self, source: str) -> CompilerOptions:
        for parent in PurePosixPath(source).parents:
            for config in ("tsconfig.json", "jsconfig.json"):
                candidate = (parent / config).as_posix()
                if self.index.exists(candidate):
                    return self.read_options(candidate)
        return CompilerOptions()

    def probe(self, path: str) -> str | None:
        path = posixpath.normpath(path)
        if not inside(path):
            return None
        suffix = posixpath.splitext(path)[1]
        stems = [path]
        if suffix in COMPILED:
            stems.extend(path.removesuffix(suffix) + ext for ext in COMPILED[suffix])
        stems.extend(path + ext for ext in EXTENSIONS)
        stems.extend(f"{path}/{name}{ext}" for name in ("index", "public_api") for ext in EXTENSIONS)
        return next(
            (
                candidate
                for candidate in stems
                if self.index.exists(candidate) and any(candidate.endswith(ext) for ext in EXTENSIONS)
            ),
            None,
        )

    def alias(self, spec: str, options: CompilerOptions) -> tuple[str | None, bool]:
        patterns = sorted(options.aliases, key=lambda key: ("*" in key, -len(key.split("*")[0]), key))
        for pattern in patterns:
            front, star, back = pattern.partition("*")
            if (not star and spec != pattern) or (
                star
                and (
                    not spec.startswith(front)
                    or not spec.endswith(back)
                    or len(spec) < len(front) + len(back)
                )
            ):
                continue
            middle = spec[len(front) : len(spec) - len(back) if back else None] if star else ""
            for candidate in options.aliases[pattern]:
                path = self.probe(posixpath.join(options.alias_base, candidate.replace("*", middle)))
                if path:
                    return path, True
            return None, True
        return None, False

    def workspace(self, package: str, subpath: str) -> tuple[str | None, bool]:
        candidates: set[str] = set()
        packages = self.packages.get(package, [])
        for root, manifest in packages:
            entries: list[str] = []
            exports = manifest.get("exports")
            if isinstance(exports, dict):
                exports = exports.get("./" + subpath if subpath else ".", exports if not subpath else None)
            if isinstance(exports, str):
                entries.append(exports)
            elif isinstance(exports, dict):
                entries.extend(
                    exports[key]
                    for key in ("types", "import", "default", "require")
                    if isinstance(exports.get(key), str)
                )
            if subpath:
                entries.append(subpath)
            else:
                entries.extend(
                    manifest[key] for key in ("types", "module", "main") if isinstance(manifest.get(key), str)
                )
                entries.extend(("index", "src/index", "public_api", "src/public_api"))
            for entry in entries:
                target = self.probe(posixpath.join(root, entry))
                if target:
                    candidates.add(target)
                    break
        return (next(iter(candidates)) if len(candidates) == 1 else None), len(packages) > 1 or len(
            candidates
        ) > 1

    def resolve(self, file: SyntaxFile) -> tuple[ResolvedImport, ...]:
        options = self.options_for(file.path)
        items = []
        for ref in file.imports:
            spec = ref.specifier
            kinds: dict[str, ResolveKind] = {
                "reexport": "reexport",
                "require": "require",
                "dynamic": "dynamic",
            }
            kind = kinds.get(ref.kind, "import")
            package, subpath = package_parts(spec)
            target: str | None = None
            external: str | None = None
            method: str | None = None
            status = ResolutionStatus.UNRESOLVED_LOCAL
            if spec.startswith((".", "/")):
                base = posixpath.dirname(file.path) if not spec.startswith("/") else ""
                target = self.probe(posixpath.join(base, spec.lstrip("/") if not base else spec))
                method = "relative"
                if target is None and PurePosixPath(spec).suffix in ASSETS:
                    status = ResolutionStatus.UNRESOLVED_ASSET
            else:
                target, alias = self.alias(spec, options)
                if alias:
                    method = "tsconfig_paths"
                if target is None and options.base is not None:
                    target = self.probe(posixpath.join(options.base, spec))
                    if target is not None:
                        method = "base_url"
                if target is None:
                    target, ambiguous = self.workspace(package, subpath)
                    if target is not None or package in self.packages:
                        method = "workspace"
                        if ambiguous and target is None:
                            status = ResolutionStatus.AMBIGUOUS
                    elif not alias:
                        status = ResolutionStatus.EXTERNAL
                        external = package
            if target is not None:
                status = ResolutionStatus.RESOLVED
            items.append(
                ResolvedImport(
                    source=file.path,
                    target=target,
                    target_kind="file" if target is not None else None,
                    external=external,
                    ecosystem="npm" if external is not None else None,
                    span=self.index.span(file.path, ref.span),
                    type_only=ref.type_only,
                    kind=kind,
                    status=status,
                    method=method,
                    language=file.language,
                )
            )
        return tuple(items)
