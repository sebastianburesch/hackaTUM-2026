"""``parse.tests`` (BE-17) → ``tests.inventory``.

Test files: inventory class ``test`` or a path/name pattern from ``rules/filters/tests.yaml``. Framework: the language
plugin hook ``test_framework`` first, then an import table below. Referenced production files: resolved imports of
the test (``deps.internal``; a Go package directory expands to its production files) plus the name mapping
``FooTest``/``foo.spec.ts``/``test_foo.py``/``foo_test.go`` ↔ ``Foo``/``foo``. Nothing is executed (2.1)."""

import posixpath
import re
from collections import defaultdict
from typing import ClassVar, Literal

from app.contracts.stages import Scope, Stage
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile, SourceRole
from app.domain.models.parse import DependencyEdges, ResolutionStatus
from app.domain.models.syntax import SyntaxFile, SyntaxIndex
from app.domain.models.testing import TestFile, TestInventory
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import NoParams, PipelineStep, StepParams, StepResult
from app.steps.testing._common import note, test_patterns

FRAMEWORK_IMPORTS: tuple[tuple[str, str], ...] = (
    ("org.junit.jupiter", "junit5"),
    ("org.junit.", "junit4"),
    ("junit.framework", "junit3"),
    ("org.testng", "testng"),
    ("io.kotest", "kotest"),
    ("org.spockframework", "spock"),
    ("@angular/core/testing", "jasmine"),
    ("vitest", "vitest"),
    ("@jest/globals", "jest"),
    ("jest", "jest"),
    ("mocha", "mocha"),
    ("@playwright/test", "playwright"),
    ("cypress", "cypress"),
    ("@testing-library/", "testing-library"),
    ("pytest", "pytest"),
    ("unittest", "unittest"),
    ("testing", "go-testing"),
    ("github.com/stretchr/testify", "testify"),
)
"""Import prefix → framework; the first match wins (more specific prefixes first)."""

_TEST_NAME = re.compile(
    r"^(?:test_(?P<py>.+)|(?P<pre>.+?)(?:Tests?|IT|IntegrationTest|Spec)|(?P<js>.+?)\.(?:spec|test)|(?P<suf>.+?)_test)$"
)
_E2E = re.compile(r"(^|/)(e2e|cypress|playwright|acceptance)(/|$)", re.I)
_INTEGRATION = re.compile(r"(IT|IntegrationTests?)$|(^|/)(integration|it)(/|$)|\.integration\.", re.I)
_TEST_ROOT = re.compile(r"(^|/)(src/(test|androidTest|testFixtures)|tests?|__tests__|spec)/")
_MAIN_ROOT = re.compile(r"(^|/)(src/main|src|lib|app)/")


def stem(path: str) -> str:
    name = posixpath.basename(path)
    return name.split(".", 1)[0] if not name.startswith(".") else name


def subject_name(path: str) -> str | None:
    """``FooTest.java`` → ``Foo``, ``foo.spec.ts`` → ``foo``, ``test_foo.py`` → ``foo``, ``foo_test.go`` → ``foo``."""
    name = posixpath.basename(path)
    base = name.rsplit(".", 1)[0] if "." in name else name
    match = _TEST_NAME.match(base)
    if match is None:
        return None
    return next(v for v in match.groupdict().values() if v)


def kind_of(path: str) -> Literal["unit", "integration", "e2e", "unknown"]:
    if _E2E.search(path):
        return "e2e"
    base = posixpath.basename(path).rsplit(".", 1)[0]
    if _INTEGRATION.search(base) or _INTEGRATION.search(posixpath.dirname(path) + "/"):
        return "integration"
    return "unit"


def _matches(specifier: str, prefix: str) -> bool:
    if prefix.endswith((".", "/")):
        return specifier.startswith(prefix)
    return specifier == prefix or specifier.startswith((prefix + ".", prefix + "/"))


def framework_of(ctx: StepContext, syntax: SyntaxFile | None) -> str | None:
    if syntax is None:
        return None
    plugin = ctx.languages.best_for(syntax.path)
    from_plugin = plugin.test_framework(syntax) if plugin is not None else None
    # the Java plugin reports "junit" for JUnit 3/4/5; the import table distinguishes the generations
    if from_plugin and from_plugin != "junit":
        return from_plugin
    specifiers = [ref.specifier for ref in syntax.imports]
    for prefix, framework in FRAMEWORK_IMPORTS:
        if any(_matches(s, prefix) for s in specifiers):
            return framework
    return from_plugin


def relative_package(path: str, root: re.Pattern[str]) -> str:
    """Directory of ``path`` below its source/test root (``src/test/java/a/b/X.java`` → ``java/a/b``)."""
    directory = posixpath.dirname(path)
    match = root.search(directory + "/")
    return (directory + "/")[match.end() :].rstrip("/") if match else directory


def is_production(file: InventoryFile) -> bool:
    return file.file_class is FileClass.SOURCE and file.role is not SourceRole.TOOLING


@register_step
class ParseTestsStep(PipelineStep):
    id: ClassVar[str] = "parse.tests"
    module_id: ClassVar[str] = "be-17"
    stage = Stage.PARSE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("inventory.files",)
    optional_requires: ClassVar[tuple[str, ...]] = ("syntax.files", "deps.internal")
    provides: ClassVar[tuple[str, ...]] = ("tests.inventory",)
    analysis_kinds: ClassVar[frozenset[str]] = frozenset({"repo"})
    Params: ClassVar[type[StepParams]] = NoParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        syntax_index = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        syntax = syntax_index.by_path() if syntax_index is not None else {}
        deps = ctx.inputs.maybe("deps.internal", DependencyEdges)
        patterns = test_patterns()
        tests = [
            f
            for f in inventory.files
            if not f.too_large
            and f.file_class
            not in (FileClass.GENERATED, FileClass.VENDORED, FileClass.BINARY, FileClass.ASSET)
            and (
                f.file_class is FileClass.TEST
                or (f.file_class is FileClass.SOURCE and patterns.matches(f.path))
            )
            and f.language is not None
        ]
        test_paths = {f.path for f in tests}
        production = [f for f in inventory.files if is_production(f) and f.path not in test_paths]
        production_paths = {f.path for f in production}
        by_dir: dict[str, list[str]] = defaultdict(list)
        by_stem: dict[tuple[str | None, str], list[str]] = defaultdict(list)
        for file in production:
            by_dir[posixpath.dirname(file.path)].append(file.path)
            by_stem[(file.language, stem(file.path).lower())].append(file.path)
        imported: dict[str, set[str]] = defaultdict(set)
        if deps is not None:
            for ref in deps.imports:
                if (
                    ref.status is not ResolutionStatus.RESOLVED
                    or ref.source not in test_paths
                    or ref.target is None
                ):
                    continue
                if ref.target_kind == "dir":
                    imported[ref.source].update(by_dir.get(ref.target, ()))
                elif ref.target in production_paths:
                    imported[ref.source].add(ref.target)
        files = []
        for test in sorted(tests, key=lambda f: f.path):
            referenced = set(imported.get(test.path, ()))
            name = subject_name(test.path)
            if name is not None:
                candidates = by_stem.get((test.language, name.lower()), [])
                package = relative_package(test.path, _TEST_ROOT)
                same_package = [c for c in candidates if relative_package(c, _MAIN_ROOT) == package]
                if same_package:
                    referenced.update(same_package)
                elif len(candidates) == 1:
                    referenced.update(candidates)
            files.append(
                TestFile(
                    path=test.path,
                    framework=framework_of(ctx, syntax.get(test.path)),
                    kind=kind_of(test.path),
                    referenced_files=tuple(sorted(referenced)),
                )
            )
        coverage = None
        if deps is None:
            coverage = note(self, "reduced", "ohne deps.internal: Testreferenzen nur über Namenszuordnung")
        return StepResult(artifacts={"tests.inventory": TestInventory(files=tuple(files))}, coverage=coverage)
