"""``analyze.tests`` (BE-17) → ``tests.summary``, ``TST-001``, ``TST-002``.

- test/production code-line ratio and test file share, per repo and module;
- **test co-evolution**: share of commits that change production code *and* tests, per month (window 12 months);
- **statisch geschätzte Testreferenzierung**: share of production files a test references directly (imports or the
  ``FooTest`` ↔ ``Foo`` name mapping from ``parse.tests``) and within two hops (test → A → B via ``deps.internal``).
  This is never called "Coverage" (Abschnitt 2.5): no test is executed.
- ``TST-001``: module with production code that no test references; ``TST-002``: significantly decreasing monthly
  co-evolution (Mann-Kendall, ``mann1945``)."""

from collections import defaultdict
from datetime import timedelta
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.algorithms.stats import mann_kendall
from app.domain.fingerprint import grouped_anchor
from app.domain.ids import file_id
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.findings import Finding
from app.domain.models.graph import ModulePartition
from app.domain.models.history import CommitLog
from app.domain.models.inventory import FileClass, FileInventory
from app.domain.models.parse import DependencyEdges, LocTable, ResolutionStatus
from app.domain.models.testing import ModuleTestStats, TestInventory, TestSummary
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.testing._common import REPO, fact, metric_table, note, pct, r6, ratio, test_patterns
from app.steps.testing.inventory import is_production


class TestsParams(StepParams):
    __test__ = False  # not a pytest test class

    window_days: int = Field(default=365, ge=1)
    min_module_files: int = Field(default=3, ge=1)
    """TST-001 only for modules with at least this many production files."""
    max_findings: int = Field(default=10, ge=0)
    min_months: int = Field(default=6, ge=3)
    """TST-002 needs at least this many months with production commits."""
    min_month_commits: int = Field(default=3, ge=1)
    alpha: float = Field(default=0.05, gt=0.0, lt=1.0)


def monthly_coevolution(
    log: CommitLog,
    is_test: dict[str, bool],
    production: set[str],
    start_days: int,
    ctx: StepContext,
    min_commits: int,
) -> tuple[float | None, list[tuple[str, float]]]:
    """(overall share, [(month, share)]) over relevant commits in the window; a commit counts when it changes a
    production file; it co-evolves when it also changes a test file."""
    start = ctx.clock.now() - timedelta(days=start_days)
    per_month: dict[str, list[bool]] = defaultdict(list)
    for commit in log.commits:
        if commit.is_merge or commit.is_bot or commit.is_mass_change or commit.committer_date <= start:
            continue
        paths = {c.path for c in commit.files}
        if not paths & production:
            continue
        month = f"{commit.committer_date.year:04d}-{commit.committer_date.month:02d}"
        per_month[month].append(any(is_test.get(p, False) for p in paths))
    flags = [f for values in per_month.values() for f in values]
    overall = ratio(sum(flags), len(flags))
    series = [
        (month, r6(sum(values) / len(values)))
        for month, values in sorted(per_month.items())
        if len(values) >= min_commits
    ]
    return overall, series


@register_step
class AnalyzeTestsStep(PipelineStep):
    id: ClassVar[str] = "analyze.tests"
    module_id: ClassVar[str] = "be-17"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("tests.inventory",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "inventory.files",
        "syntax.files",
        "deps.internal",
        "model.modules",
        "history.commits",
        "metrics.loc",
    )
    provides: ClassVar[tuple[str, ...]] = ("tests.summary", "metrics/analyze.tests", "findings/analyze.tests")
    Params: ClassVar[type[StepParams]] = TestsParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, TestsParams)
        tests = ctx.inputs.get("tests.inventory", TestInventory)
        inventory = ctx.inputs.maybe("inventory.files", FileInventory)
        loc_table = ctx.inputs.maybe("metrics.loc", LocTable)
        loc = loc_table.code_lines() if loc_table is not None else {}
        deps = ctx.inputs.maybe("deps.internal", DependencyEdges)
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        log = ctx.inputs.maybe("history.commits", CommitLog)
        test_paths = {t.path for t in tests.files}
        patterns = test_patterns()
        if inventory is not None:
            production = {f.path for f in inventory.files if is_production(f) and f.path not in test_paths}
            is_test = {
                f.path: f.path in test_paths or f.file_class is FileClass.TEST for f in inventory.files
            }
        else:
            production = {p for p in loc if p not in test_paths and not patterns.matches(p)}
            is_test = dict.fromkeys(test_paths, True)
        direct = {ref for t in tests.files for ref in t.referenced_files if ref in production}
        two_hop = set(direct)
        if deps is not None:
            outgoing: dict[str, set[str]] = defaultdict(set)
            for ref in deps.imports:
                if (
                    ref.status is ResolutionStatus.RESOLVED
                    and ref.target_kind == "file"
                    and ref.target is not None
                ):
                    outgoing[ref.source].add(ref.target)
            for source in direct:
                two_hop |= outgoing.get(source, set()) & production
        test_lines = sum(loc.get(p, 0) for p in test_paths)
        production_lines = sum(loc.get(p, 0) for p in production)
        modules = self._modules(partition, production, test_paths, direct, loc)
        coevolution: float | None = None
        series: list[tuple[str, float]] = []
        if log is not None:
            coevolution, series = monthly_coevolution(
                log, is_test, production, params.window_days, ctx, params.min_month_commits
            )
        summary = TestSummary(
            test_lines=test_lines,
            production_lines=production_lines,
            test_ratio=ratio(test_lines, production_lines) if loc else None,
            test_file_share=ratio(len(test_paths), len(test_paths) + len(production)),
            coevolution=coevolution,
            static_reference_share=ratio(len(direct), len(production)),
            static_reference_2hop_share=ratio(len(two_hop), len(production)) if deps is not None else None,
            modules=tuple(modules),
        )
        rows: list[tuple[str, str, float | None]] = [
            ("test_ratio", REPO, summary.test_ratio),
            ("test_file_share", REPO, summary.test_file_share),
            ("test_coevolution", REPO, coevolution),
            ("static_reference_share", REPO, summary.static_reference_share),
            ("static_reference_2hop_share", REPO, summary.static_reference_2hop_share),
            ("test_files", REPO, float(len(test_paths))),
        ]
        for m in modules:
            rows += [
                ("test_ratio", m.module_id, m.test_ratio),
                ("static_reference_share", m.module_id, m.static_reference_share),
            ]
        findings = self._tst001(ctx, params, partition, production, direct, loc)
        findings += self._tst002(ctx, params, series)
        notes = []
        if not loc:
            notes.append("ohne metrics.loc keine Zeilenverhältnisse")
        if deps is None:
            notes.append("ohne deps.internal keine 2-Hop-Referenzierung")
        if log is None:
            notes.append("ohne history.commits keine Test-Koevolution")
        coverage = note(self, "reduced", "; ".join(notes)) if notes else None
        return StepResult(
            artifacts={"tests.summary": summary},
            findings=findings,
            metrics=metric_table(self.id, rows),
            coverage=coverage,
        )

    def _modules(
        self,
        partition: ModulePartition | None,
        production: set[str],
        tests: set[str],
        direct: set[str],
        loc: dict[str, int],
    ) -> list[ModuleTestStats]:
        if partition is None:
            return []
        prod: dict[str, list[str]] = defaultdict(list)
        test: dict[str, list[str]] = defaultdict(list)
        for fid, owner in partition.assignment.items():
            path = fid.removeprefix("file:")
            if path in production:
                prod[owner].append(path)
            elif path in tests:
                test[owner].append(path)
        result = []
        for module in partition.modules:
            p_files, t_files = prod.get(module.id, []), test.get(module.id, [])
            p_lines = sum(loc.get(p, 0) for p in p_files)
            t_lines = sum(loc.get(p, 0) for p in t_files)
            result.append(
                ModuleTestStats(
                    module_id=module.id,
                    test_lines=t_lines,
                    production_lines=p_lines,
                    test_ratio=ratio(t_lines, p_lines) if loc else None,
                    static_reference_share=ratio(sum(p in direct for p in p_files), len(p_files)),
                )
            )
        return result

    def _tst001(
        self,
        ctx: StepContext,
        params: TestsParams,
        partition: ModulePartition | None,
        production: set[str],
        direct: set[str],
        loc: dict[str, int],
    ) -> tuple[Finding, ...]:
        if partition is None:
            return ()
        names = {m.id: m.name for m in partition.modules}
        files: dict[str, list[str]] = defaultdict(list)
        for fid, module in partition.assignment.items():
            path = fid.removeprefix("file:")
            if path in production:
                files[module].append(path)
        untested = [
            (module, sorted(paths))
            for module, paths in files.items()
            if len(paths) >= params.min_module_files and not any(p in direct for p in paths)
        ]
        untested.sort(key=lambda item: (-sum(loc.get(p, 0) for p in item[1]), item[0]))
        fb = ctx.findings.for_step(self)
        for module, paths in untested[: params.max_findings]:
            lines = sum(loc.get(p, 0) for p in paths)
            spans = tuple(
                ctx.span(p, LineSpan(start_line=1, end_line=max(1, loc.get(p, 1)))) for p in paths[:20]
            )
            fb.add(
                rule_id="TST-001",
                entities=(module,),
                facts=(
                    fact(
                        self,
                        "static_reference_share",
                        module,
                        0.0,
                        f"0 von {len(paths)} Produktivdateien werden von Tests referenziert (statisch geschätzt)",
                        unit="ratio",
                        spans=spans[:5],
                    ),
                ),
                occurrences=spans,
                anchor=grouped_anchor("untested", module),
                template_vars={"module": names.get(module, module), "files": len(paths), "lines": lines},
            )
        return fb.build()

    def _tst002(
        self, ctx: StepContext, params: TestsParams, series: list[tuple[str, float]]
    ) -> tuple[Finding, ...]:
        if len(series) < params.min_months:
            return ()
        trend = mann_kendall([v for _, v in series], params.alpha)
        if trend is None or trend.trend != "decreasing":
            return ()
        half = len(series) // 2
        first = r6(sum(v for _, v in series[:half]) / half)
        last = r6(sum(v for _, v in series[half:]) / (len(series) - half))
        log = ctx.inputs.maybe("history.commits", CommitLog)
        anchor_span: tuple[CodeSpan, ...] = ()
        fb = ctx.findings.for_step(self)
        if log is not None:
            # evidence: the files changed most often without accompanying tests in the latest half of the window
            months = {m for m, _ in series[half:]}
            counts: dict[str, int] = defaultdict(int)
            for commit in log.commits:
                month = f"{commit.committer_date.year:04d}-{commit.committer_date.month:02d}"
                if month in months and not any(test_patterns().matches(c.path) for c in commit.files):
                    for change in commit.files:
                        counts[change.path] += 1
            top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
            anchor_span = tuple(ctx.span(p, LineSpan(start_line=1, end_line=1)) for p, _ in top)
        if not anchor_span:
            return ()
        fb.add(
            rule_id="TST-002",
            entities=(REPO, *(file_id(s.path) for s in anchor_span)),
            facts=(
                fact(
                    self,
                    "test_coevolution",
                    REPO,
                    last,
                    f"Test-Koevolution {pct(first)} → {pct(last)} (Mann-Kendall p = {trend.p:.3f})",
                    unit="ratio",
                    spans=anchor_span,
                ),
            ),
            occurrences=anchor_span,
            anchor=grouped_anchor("coevolution_trend", REPO),
            template_vars={
                "first": first,
                "last": last,
                "first_month": series[0][0],
                "last_month": series[-1][0],
                "p": r6(trend.p),
                "months": len(series),
            },
        )
        return fb.build()
