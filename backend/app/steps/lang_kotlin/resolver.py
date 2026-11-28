"""Resolve Kotlin and Java declarations through the shared JVM index."""

import posixpath
from collections import defaultdict

from app.contracts.plugins import RepoIndex
from app.domain.models.common import LineSpan
from app.domain.models.parse import ResolutionStatus, ResolvedImport
from app.domain.models.syntax import SyntaxFile


def root_for(file: SyntaxFile) -> str | None:
    directory = posixpath.dirname(file.path)
    if not file.package:
        return directory
    suffix = file.package.replace(".", "/")
    if directory == suffix:
        return ""
    return directory.removesuffix("/" + suffix) if directory.endswith("/" + suffix) else None


class KotlinResolver:
    def __init__(self, index: RepoIndex) -> None:
        self.index = index
        self.files = {
            node.path: node
            for node in index.syntax_files()
            if node.language in {"java", "kotlin"} and root_for(node) is not None
        }
        self.packages: dict[str, set[str]] = defaultdict(set)
        for file in self.files.values():
            if file.package:
                self.packages[file.package].add(file.path)
            for decl in file.types:
                index.register_fqn("jvm", decl.qualified_name, file.path)
            if (
                file.package
                and file.language == "kotlin"
                and any(not method.owner_type for method in file.functions)
            ):
                for method in file.functions:
                    if not method.owner_type:
                        index.register_fqn("jvm", f"{file.package}.{method.name}", file.path)

    def find(self, name: str) -> tuple[str, ...]:
        while name:
            candidates = tuple(path for path in self.index.lookup_fqn("jvm", name) if path in self.files)
            if candidates:
                production = tuple(path for path in candidates if not self.files[path].is_test)
                return production or candidates
            name = name.rpartition(".")[0]
        return ()

    def resolve(self, file: SyntaxFile) -> tuple[ResolvedImport, ...]:
        if file.path not in self.files:
            return ()
        result = []
        seen: set[str] = set()
        for item in file.imports:
            specifier = item.specifier.removesuffix(".*")
            targets = (
                tuple(sorted(self.packages.get(specifier, ())))
                if item.kind == "wildcard"
                else self.find(specifier)
            )
            at = self.index.span(file.path, item.span)
            if targets and (len(targets) == 1 or item.kind == "wildcard"):
                others = tuple(target for target in targets if target != file.path)
                for target in others:
                    seen.add(target)
                    result.append(
                        ResolvedImport(
                            source=file.path,
                            target=target,
                            target_kind="file",
                            kind="import",
                            status=ResolutionStatus.RESOLVED,
                            span=at,
                            weight=1 / len(others),
                            method="jvm_fqn",
                            language=file.language,
                        )
                    )
            else:
                known = any(
                    specifier == package or specifier.startswith(package + ".") for package in self.packages
                )
                status = (
                    ResolutionStatus.AMBIGUOUS
                    if targets
                    else ResolutionStatus.UNRESOLVED_LOCAL
                    if known
                    else ResolutionStatus.EXTERNAL
                )
                result.append(
                    ResolvedImport(
                        source=file.path,
                        span=at,
                        kind="import",
                        status=status,
                        method="jvm_fqn",
                        external=specifier if status is ResolutionStatus.EXTERNAL else None,
                        ecosystem="maven",
                        language=file.language,
                    )
                )
        for name in file.type_refs:
            target_name = name if "." in name or not file.package else f"{file.package}.{name}"
            paths = self.find(target_name)
            if len(paths) != 1 or paths[0] in seen or paths[0] == file.path:
                continue
            location = int(file.raw_facts.get(f"type_ref_line:{name}", ("1",))[0])
            seen.add(paths[0])
            result.append(
                ResolvedImport(
                    source=file.path,
                    target=paths[0],
                    target_kind="file",
                    span=self.index.span(file.path, LineSpan(start_line=location, end_line=location)),
                    kind="reference" if "." in name else "same_package",
                    status=ResolutionStatus.RESOLVED,
                    method="jvm_fqn",
                    language=file.language,
                )
            )
        return tuple(result)
