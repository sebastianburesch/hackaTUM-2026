"""The language-plugin contract end to end (Abschnitt 12.6, 13.2, 13.3): a minimal test plugin goes through
``parse.syntax`` (blob cache, tier selection), the ``parse_blobs`` fan-out (parent claims its own children) and
``parse.imports`` (resolver, RepoIndex, FQN index, coverage). This is the template for BE-02…BE-07."""

import re
from collections.abc import Iterable
from pathlib import Path

from app.contracts.artifacts import Key
from app.contracts.plugins import BaseLanguagePlugin, ImportResolver, RepoIndex
from app.domain.models.common import LineSpan, Tier
from app.domain.models.parse import DependencyEdges, ImportCoverage, ResolutionStatus, ResolvedImport
from app.domain.models.syntax import Capability, ImportRef, SyntaxFile, SyntaxIndex
from app.pipeline.config import ParseConfig
from app.pipeline.language import LanguageRegistry
from app.services.analyses import RepoInput
from tests.conftest import BackendFactory, drain

_PACKAGE = re.compile(rb"^package ([\w.]+);", re.M)
_IMPORT = re.compile(rb"^import (static )?([\w.]+);", re.M)


class FqnResolver:
    def __init__(self, index: RepoIndex) -> None:
        self._index = index
        for file in index.syntax_files("java"):
            for name in file.identifiers.get("class", ()):  # type: ignore[call-overload]
                index.register_fqn("jvm", f"{file.package}.{name}", file.path)

    def resolve(self, file: SyntaxFile) -> Iterable[ResolvedImport]:
        for imp in file.imports:
            targets = self._index.lookup_fqn("jvm", imp.specifier)
            span = self._index.span(file.path, imp.span)
            if len(targets) == 1:
                yield ResolvedImport(
                    source=file.path,
                    target=targets[0],
                    target_kind="file",
                    span=span,
                    kind="import",
                    status=ResolutionStatus.RESOLVED,
                    method="jvm_fqn",
                )
            else:
                yield ResolvedImport(
                    source=file.path,
                    external=".".join(imp.specifier.split(".")[:3]),
                    ecosystem="maven",
                    span=span,
                    kind="import",
                    status=ResolutionStatus.EXTERNAL,
                )


class TestJavaPlugin(BaseLanguagePlugin):
    __test__ = False
    id = "test-java"
    display = "Java (test)"
    version = "1"
    tier = Tier.PRECISE
    extensions = frozenset({".java"})
    separator = "."
    calls = 0

    def parse(self, path: str, source: bytes) -> SyntaxFile:
        TestJavaPlugin.calls += 1
        package = _PACKAGE.search(source)
        imports = []
        for match in _IMPORT.finditer(source):
            line = source[: match.start()].count(b"\n") + 1
            imports.append(
                ImportRef(
                    raw=match.group(0).decode(),
                    specifier=match.group(2).decode(),
                    span=LineSpan(start_line=line, end_line=line),
                )
            )
        stem = Path(path).stem
        return SyntaxFile(
            path=path,
            blob="pending",
            language="java",
            tier=Tier.PRECISE,
            plugin_id=self.id,
            plugin_version=self.version,
            capabilities=frozenset({Capability.IMPORTS, Capability.IDENTIFIERS}),
            package=package.group(1).decode() if package else None,
            imports=tuple(imports),
            identifiers={"class": (stem,)},  # type: ignore[dict-item]
        )

    def resolver(self, index: RepoIndex) -> ImportResolver:
        return FqnResolver(index)


def _analyze(backend_factory: BackendFactory, repo: Path, *, fanout: bool) -> tuple[object, object]:
    backend = backend_factory()
    backend.languages = LanguageRegistry((TestJavaPlugin(),))
    if fanout:
        backend.config = backend.config.model_copy(
            update={"parse": ParseConfig(blob_fanout_threshold=1, blob_batch_size=3)}
        )
    backend.config = backend.config.model_copy(update={"stubs": ()})
    project, _ = backend.service.create_project(
        "x", [RepoInput(url="https://github.com/reposcope-fixtures/layered-java", key="layered-java")]
    )
    result = backend.service.request_analyses(project.id, local_paths={"layered-java": str(repo)})
    drain(backend)
    return backend, backend.metadata.analyses.get(result.analysis_ids[0])


def test_plugin_contract_with_fanout_and_blob_cache(
    backend_factory: BackendFactory, fixture_repos: dict[str, Path]
) -> None:
    TestJavaPlugin.calls = 0
    backend, analysis = _analyze(backend_factory, fixture_repos["layered-java"], fanout=True)
    assert analysis.status == "succeeded", analysis.error  # type: ignore[attr-defined]
    children = [j for j in backend.metadata.jobs.children(analysis.job_id)]  # type: ignore[attr-defined]
    assert children and all(c.type == "parse_blobs" and c.status == "succeeded" for c in children)
    syntax = backend.artifacts.get(analysis, Key.SYNTAX_FILES, SyntaxIndex)  # type: ignore[attr-defined]
    java = [f for f in syntax.files if f.language == "java"]
    assert java and all(f.tier is Tier.PRECISE and f.plugin_id == "test-java" for f in java)
    assert all(f.blob != "pending" for f in java)  # blob id stamped by the backbone
    assert any(f.is_test for f in java)
    edges = backend.artifacts.get(analysis, Key.DEPS_INTERNAL, DependencyEdges)  # type: ignore[attr-defined]
    pairs = {(e.source.rsplit("/", 1)[1], e.target.rsplit("/", 1)[1]) for e in edges.imports if e.target}
    assert ("OrderService.java", "PaymentService.java") in pairs
    assert ("PaymentService.java", "OrderRepository.java") in pairs
    coverage = backend.artifacts.get(analysis, Key.COVERAGE_IMPORTS, ImportCoverage)  # type: ignore[attr-defined]
    assert coverage.resolution_rate == 1.0
    assert TestJavaPlugin.calls >= len(java)
    runs = backend.metadata.step_runs.list_for_analysis(analysis.id)  # type: ignore[attr-defined]
    assert any(r.step_id == "parse.syntax" and "hits=" in r.message for r in runs)
