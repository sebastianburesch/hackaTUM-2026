"""Resolve imports using statically declared go.mod module roots."""

import posixpath
import re

from app.contracts.plugins import RepoIndex
from app.domain.models.parse import ResolutionStatus, ResolvedImport
from app.domain.models.syntax import SyntaxFile

MODULE = re.compile(r'^\s*module[ \t]+(?:"([^"]+)"|([^\s]+))', re.MULTILINE)


class GoResolver:
    def __init__(self, index: RepoIndex) -> None:
        self.index = index
        modules = []
        for path in index.paths:
            if path.rsplit("/", 1)[-1] == "go.mod" and (match := MODULE.search(index.read_text(path) or "")):
                modules.append((match[1] or match[2], posixpath.dirname(path)))
        self.modules = tuple(sorted(modules, key=lambda item: (-len(item[0]), item)))
        self.directories = {posixpath.dirname(path) for path in index.paths_for_language("go")}

    def resolve(self, file: SyntaxFile) -> tuple[ResolvedImport, ...]:
        result = []
        for item in file.imports:
            options = [
                (module, root)
                for module, root in self.modules
                if item.specifier == module or item.specifier.startswith(module + "/")
            ]
            targets: set[str] = set()
            if options:
                length = len(options[0][0])
                for module, root in options:
                    if len(module) != length:
                        break
                    relative = item.specifier[len(module) :].lstrip("/")
                    target = posixpath.join(root, relative).rstrip("/")
                    if target and target in self.directories:
                        targets.add(target)
            status = (
                ResolutionStatus.RESOLVED
                if len(targets) == 1
                else ResolutionStatus.AMBIGUOUS
                if targets
                else ResolutionStatus.UNRESOLVED_LOCAL
                if options
                else ResolutionStatus.EXTERNAL
            )
            result.append(
                ResolvedImport(
                    source=file.path,
                    target=next(iter(targets)) if len(targets) == 1 else None,
                    target_kind="dir" if len(targets) == 1 else None,
                    span=self.index.span(file.path, item.span),
                    kind="import",
                    status=status,
                    external=item.specifier if not options else None,
                    ecosystem="go",
                    method="go_module",
                    language="go",
                )
            )
        return tuple(result)
