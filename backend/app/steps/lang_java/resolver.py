"""JVM import and same-package reference resolution."""

import posixpath
from collections import defaultdict
from collections.abc import Iterable

from app.contracts.plugins import RepoIndex
from app.domain.models.common import LineSpan
from app.domain.models.parse import ResolutionStatus, ResolvedImport, ResolveKind
from app.domain.models.syntax import SyntaxFile


def source_root(file: SyntaxFile) -> str | None:
    directory = posixpath.dirname(file.path)
    if not file.package:
        return directory
    suffix = file.package.replace(".", "/")
    if directory == suffix:
        return ""
    if directory.endswith("/" + suffix):
        return directory[: -(len(suffix) + 1)]
    return None


class JavaResolver:
    def __init__(self, index: RepoIndex) -> None:
        self.index = index
        self.files = {f.path: f for f in index.syntax_files() if f.language in {"java", "kotlin"}}
        self.packages: dict[str, set[str]] = defaultdict(set)
        for path, file in sorted(self.files.items()):
            if source_root(file) is None:
                continue
            for decl in file.types:
                index.register_fqn("jvm", decl.qualified_name, path)
            if file.types:
                self.packages[file.package or ""].add(path)

    def resolve_fqn(self, fqn: str) -> tuple[str, ...]:
        while fqn:
            candidates = self.index.lookup_fqn("jvm", fqn)
            if candidates:
                production = tuple(
                    path for path in candidates if path in self.files and not self.files[path].is_test
                )
                return production or candidates
            fqn = fqn.rpartition(".")[0]
        return ()

    def resolve(self, file: SyntaxFile) -> Iterable[ResolvedImport]:
        if source_root(file) is None:
            return
        imported: set[str] = set()
        local_package = file.package or ""
        for ref in file.imports:
            specifier = ref.specifier.removesuffix(".*")
            is_wildcard = ref.kind == "wildcard"
            candidates = (
                tuple(sorted(self.packages.get(specifier, ())))
                if is_wildcard
                else self.resolve_fqn(specifier)
            )
            targets = tuple(path for path in candidates if path != file.path)
            at = self.index.span(file.path, ref.span)
            if targets and (is_wildcard or len(candidates) == 1):
                for target in targets:
                    imported.add(target)
                    yield ResolvedImport(
                        source=file.path,
                        target=target,
                        target_kind="file",
                        span=at,
                        kind="import",
                        status=ResolutionStatus.RESOLVED,
                        method="jvm_fqn",
                        weight=1 / len(targets),
                        type_only=ref.type_only,
                        language=file.language,
                    )
            elif len(candidates) > 1:
                yield ResolvedImport(
                    source=file.path,
                    span=at,
                    kind="import",
                    status=ResolutionStatus.AMBIGUOUS,
                    method="jvm_fqn",
                    language=file.language,
                )
            elif not candidates:
                known = any(specifier == p or specifier.startswith(p + ".") for p in self.packages if p)
                yield ResolvedImport(
                    source=file.path,
                    span=at,
                    kind="import",
                    status=ResolutionStatus.UNRESOLVED_LOCAL if known else ResolutionStatus.EXTERNAL,
                    external=None if known else specifier,
                    ecosystem="maven",
                    language=file.language,
                )
        for reference in file.type_refs:
            if "." in reference:
                qualified = reference
                classification: ResolveKind = "reference"
            else:
                qualified = f"{local_package}.{reference}" if local_package else reference
                classification = "same_package"
            candidates = self.resolve_fqn(qualified)
            if len(candidates) != 1 or candidates[0] in imported or candidates[0] == file.path:
                continue
            imported.add(candidates[0])
            line = LineSpan(start_line=1, end_line=1)
            fact = file.raw_facts.get(f"type_ref_line:{reference}")
            if fact:
                location = int(fact[0])
                line = LineSpan(start_line=location, end_line=location)
            yield ResolvedImport(
                source=file.path,
                target=candidates[0],
                target_kind="file",
                span=self.index.span(file.path, line),
                kind=classification,
                status=ResolutionStatus.RESOLVED,
                language=file.language,
                method="jvm_fqn",
            )
