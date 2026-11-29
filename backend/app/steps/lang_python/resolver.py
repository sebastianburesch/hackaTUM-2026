"""Statically resolve Python imports against repository module paths."""

import posixpath
from collections import defaultdict
from pathlib import PurePosixPath

from app.contracts.plugins import RepoIndex
from app.domain.models.parse import ResolutionStatus, ResolvedImport
from app.domain.models.syntax import SyntaxFile


class PythonResolver:
    def __init__(self, index: RepoIndex) -> None:
        self.index = index
        self.modules: dict[str, set[str]] = defaultdict(set)
        paths = index.paths_for_language("python")
        roots = {
            "",
            *(
                posixpath.dirname(path)
                for path in index.paths
                if path.endswith(("/pyproject.toml", "/setup.cfg"))
            ),
        }
        roots.update(f"{root}/src" if root else "src" for root in tuple(roots))
        self.roots = tuple(sorted(roots, key=lambda root: (-len(root), root)))
        for path in paths:
            if not path.endswith((".py", ".pyi")):
                continue
            for root in self.roots:
                if not root or path.startswith(root + "/"):
                    relative = path[len(root) + 1 :] if root else path
                    if relative in {"__init__.py", "__init__.pyi"}:
                        continue
                    module = relative.rsplit(".", 1)[0].removesuffix("/__init__").replace("/", ".")
                    self.modules[module].add(path)

    def local_paths(self, directory: str, name: str) -> tuple[str, ...]:
        stem = posixpath.normpath(posixpath.join(directory, name.replace(".", "/")))
        if stem == ".." or stem.startswith(("../", "/")):
            return ()
        if stem == ".":
            stem = ""
        prefix = stem + "/" if stem else ""
        candidates = (
            stem + ".py",
            stem + ".pyi",
            prefix + "__init__.py",
            prefix + "__init__.pyi",
        )
        return tuple(path for path in candidates if self.index.exists(path))[:1]

    def targets(
        self, source: str, specifier: str, names: tuple[str, ...]
    ) -> tuple[tuple[str, ...], ResolutionStatus]:
        leading = len(specifier) - len(specifier.lstrip("."))
        base = specifier[leading:]
        if leading:
            roots = [root for root in self.roots if root and source.startswith(root + "/")]
            boundary = PurePosixPath(roots[0]) if roots else PurePosixPath(".")
            directory = PurePosixPath(source).parent
            for _ in range(leading - 1):
                if directory == boundary or str(directory) == ".":
                    return (), ResolutionStatus.UNRESOLVED_LOCAL
                directory = directory.parent
            subs = tuple(
                path
                for name in names
                if name != "*"
                for path in self.local_paths(str(directory), ".".join(filter(None, (base, name))))
            )
            paths = subs or self.local_paths(str(directory), base)
            return tuple(
                sorted(set(paths))
            ), ResolutionStatus.RESOLVED if paths else ResolutionStatus.UNRESOLVED_LOCAL

        leafs = tuple(
            path for name in names if name != "*" for path in self.modules.get(f"{base}.{name}", ())
        )
        if leafs:
            return tuple(sorted(set(leafs))), ResolutionStatus.RESOLVED
        candidates = self.modules.get(base, set())
        if len(candidates) == 1:
            return tuple(candidates), ResolutionStatus.RESOLVED
        if candidates:
            runtime = {candidate for candidate in candidates if candidate.endswith(".py")}
            if len(runtime) == 1:
                return tuple(runtime), ResolutionStatus.RESOLVED
            return (), ResolutionStatus.AMBIGUOUS
        root = base.split(".", 1)[0]
        local = any(name == root or name.startswith(root + ".") for name in self.modules)
        return (), ResolutionStatus.UNRESOLVED_LOCAL if local else ResolutionStatus.EXTERNAL

    def resolve(self, file: SyntaxFile) -> tuple[ResolvedImport, ...]:
        result: list[ResolvedImport] = []
        for ref in file.imports:
            targets, status = self.targets(file.path, ref.specifier, ref.names)
            at = self.index.span(file.path, ref.span)
            if targets:
                result.extend(
                    ResolvedImport(
                        source=file.path,
                        target=target,
                        target_kind="file",
                        span=at,
                        kind="import",
                        status=ResolutionStatus.RESOLVED,
                        weight=1 / len(targets),
                        type_only=ref.type_only,
                        method="python_package",
                        language="python",
                    )
                    for target in targets
                    if target != file.path
                )
            else:
                external = ref.specifier.split(".", 1)[0] if status is ResolutionStatus.EXTERNAL else None
                result.append(
                    ResolvedImport(
                        source=file.path,
                        span=at,
                        kind="import",
                        status=status,
                        external=external,
                        ecosystem="pypi" if external else None,
                        method="python_package",
                        type_only=ref.type_only,
                        language="python",
                    )
                )
        return tuple(result)
