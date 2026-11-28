"""BE-16 · one targeted test per step against fixture artefacts, fixture repos or recorded tool output (0.5)."""

from pathlib import Path

import pytest

from app.adapters.tools.recorded import RecordedToolRunner
from app.domain.ids import file_id, module_id
from app.domain.models.analysis import LintSummary, StyleProfile
from app.domain.models.common import Severity
from app.domain.models.findings import FindingList
from app.domain.models.graph import ModuleInfo, ModulePartition
from app.domain.models.metrics import MetricRow, MetricTable
from app.domain.models.parse import LocEntry, LocTable, UniversalFile, UniversalIndex
from app.domain.models.syntax import IdentKind, SyntaxIndex
from app.domain.models.views import CareView, QualityLintView
from app.ports.tools import ToolName
from app.steps.parse_core.text import style
from app.steps.quality.curated import CuratedRulesStep, load_curated_rules
from app.steps.quality.dead_code import DeadCodeStep
from app.steps.quality.lint import LINT_STEPS, LintParams, LintStep, LintSummaryStep
from app.steps.quality.standard import CodingStandardStep
from app.steps.quality.style import StyleConsistencyStep
from app.steps.quality.views import CareViewStep, QualityLintViewStep
from tests.fixtures.make_repos import all_specs
from tests.fixtures.repo_spec import RepoSpec
from tests.support import load_fixture_artifacts, make_context
from tests.unit.quality.samples import write_sample

RECORDINGS = Path(__file__).with_name("recordings")
VERSIONS = {
    ToolName.RUFF: "0.17.4",
    ToolName.PMD: "7.29.0",
    ToolName.CHECKSTYLE: "14.4.0",
    ToolName.BIOME: "2.6.6",
    ToolName.SHELLCHECK: "0.11.0",
    ToolName.HADOLINT: "2.15.1",
    ToolName.EDITORCONFIG_CHECKER: "4.0.2",
}
EXPECTED_RULE = {
    "ruff": "E722",
    "pmd": "EmptyCatchBlock",
    "checkstyle": "IllegalCatch",
    "biome": "suspicious/noDebugger",
    "shellcheck": "SC2115",
    "hadolint": "DL3007",
    "editorconfig": "trailing-whitespace",
}


def checkout(spec: RepoSpec, root: Path) -> dict[str, str]:
    """Final tree of a fixture repo spec written to ``root`` (text files only)."""
    tree: dict[str, str] = {}
    for commit in spec.commits:
        for path, content in commit.changes.items():
            if content is None:
                tree.pop(path, None)
            elif isinstance(content, str):
                tree[path] = content
    for path, text in tree.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    return tree


@pytest.mark.parametrize("step_cls", LINT_STEPS, ids=lambda c: c.key)
def test_lint_step_normalizes_recorded_output_into_grouped_std001(
    step_cls: type[LintStep], tmp_path: Path
) -> None:
    root = tmp_path / "checkout"
    inventory = write_sample(root)
    tools = RecordedToolRunner(RECORDINGS, VERSIONS, dict.fromkeys(VERSIONS, "sample"))
    step = step_cls()
    ctx = make_context(
        step, tmp=tmp_path, workdir=root, tools=tools, extra_inputs={"inventory.files": inventory}
    )
    result = step.run(ctx, LintParams(min_occurrences=1, modes=("baseline", "repo_config")))
    assert result.metrics is not None
    values = {(r.metric_id, r.entity_id): r.value for r in result.metrics.rows}
    suffix = "_repo_config" if step.key == "editorconfig" else ""
    assert values[(f"lint_violations{suffix}", "repo:")]
    findings = [f for f in result.findings if f.rule_id == "STD-001"]
    assert findings
    rule = EXPECTED_RULE[step.key]
    match = next(f for f in findings if f"{step.key}/{rule}" in f.facts[0].entity_id or rule in f.title)
    assert match.occurrences and all(o.path in {f.path for f in inventory.files} for o in match.occurrences)
    if step.key == "editorconfig":
        # no baseline mode: findings come from the repository's .editorconfig, the baseline gap is reported
        assert "repo_config" in match.tags and result.coverage is not None
    else:
        assert "baseline" in match.tags
        assert values[("lint_files_checked", "repo:")] >= 1
        assert values[("lint_rule_violations", f"sym:lint:{step.key}/{rule}")] >= 1
    assert all(inv.cwd == root for inv in tools.invocations)


def test_lint_summary_reports_baseline_density_top_rules_and_missing_tools(tmp_path: Path) -> None:
    step = LintSummaryStep()
    ruff = MetricTable(
        step_id="analyze.lint.ruff",
        rows=(
            MetricRow(metric_id="lint_files_checked", entity_id="repo:", value=2),
            MetricRow(metric_id="lint_rule_severity", entity_id="sym:lint:ruff/E722", value=2),
            MetricRow(metric_id="lint_rule_severity", entity_id="sym:lint:ruff/F401", value=1),
            MetricRow(metric_id="lint_rule_violations", entity_id="sym:lint:ruff/E722", value=1),
            MetricRow(metric_id="lint_rule_violations", entity_id="sym:lint:ruff/F401", value=4),
        ),
    )
    loc = load_fixture_artifacts("layered-java", ["metrics.loc"])["metrics.loc"]
    assert isinstance(loc, LocTable)
    ctx = make_context(step, tmp=tmp_path, extra_inputs={"metrics/analyze.lint.ruff": ruff})
    summary = step.run(ctx, step.Params()).artifacts["quality.lint"]
    assert isinstance(summary, LintSummary)
    kloc = sum(e.code for e in loc.files if e.path.endswith(".java")) / 1000
    assert summary.mode == "baseline" and summary.tools == ("ruff",) and summary.total == 5
    assert summary.density_per_kloc[Severity.LOW] == pytest.approx(4 / kloc, abs=1e-5)
    assert [(r.rule, r.count) for r in summary.top_rules] == [("F401", 4), ("E722", 1)]
    assert set(summary.tools_not_applicable) == {
        "pmd",
        "checkstyle",
        "biome",
        "shellcheck",
        "hadolint",
        "editorconfig",
    }


def test_curated_rules_find_field_injection_and_transactional_private_in_layered_java(tmp_path: Path) -> None:
    root = tmp_path / "checkout"
    checkout(all_specs()["layered-java"], root)
    step = CuratedRulesStep()
    result = step.run(make_context(step, tmp=tmp_path, workdir=root), step.Params())
    by_pattern = {f.tags[1]: f for f in result.findings if f.rule_id == "PAT-001"}
    payment = "src/main/java/de/example/shop/payment/PaymentService.java"
    injection, transactional = by_pattern["field-injection"], by_pattern["transactional-private"]
    assert [(o.path, o.start_line) for o in injection.occurrences] == [(payment, 11)]
    assert [(o.path, o.start_line) for o in transactional.occurrences] == [(payment, 40)]
    assert injection.dimension == "testability" and transactional.severity == "high"
    assert injection.entity_ids == ("module:payment",)
    assert len(load_curated_rules()) <= 20


def test_coding_standard_flags_mixed_naming_conventions(tmp_path: Path) -> None:
    step = CodingStandardStep()
    syntax = load_fixture_artifacts("layered-java", ["syntax.files"])["syntax.files"]
    assert isinstance(syntax, SyntaxIndex)
    mixed = tuple(
        f"{a}_{b}" if i % 2 else f"{a}{b.title()}"
        for i, (a, b) in enumerate((f"value{i}", "item") for i in range(40))
    )
    first = syntax.files[0].model_copy(update={"identifiers": {IdentKind.METHOD: mixed}})
    ctx = make_context(
        step, tmp=tmp_path, extra_inputs={"syntax.files": SyntaxIndex(files=(first, *syntax.files[1:]))}
    )
    result = step.run(ctx, step.Params())
    assert result.metrics is not None
    values = {(r.metric_id, r.entity_id): r.value for r in result.metrics.rows}
    assert values[("convention_entropy", "repo:")] is not None
    std = [f for f in result.findings if f.rule_id == "STD-002"]
    assert len(std) == 1 and "java" in std[0].title
    assert std[0].occurrences[0].path == first.path
    assert values[("conventional_commit_share", "repo:")] is not None


def test_style_consistency_reports_expected_deviations_for_style_mixed(tmp_path: Path) -> None:
    spec = all_specs()["style-mixed"]
    tree = {p: t for p, t in spec.commits[0].changes.items() if isinstance(t, str)}
    universal = UniversalIndex(
        files=tuple(
            UniversalFile(
                path=p,
                language="typescript",
                indent_complexity_sum=1,
                indent_complexity_max=1,
                nesting_max=1,
                style=style(t, "typescript", ()),
            )
            for p, t in sorted(tree.items())
        )
    )
    loc = LocTable(
        files=tuple(
            LocEntry(path=p, language="typescript", code=len(t.splitlines()), comment=0, blank=0)
            for p, t in sorted(tree.items())
        )
    )
    legacy = ("src/b.ts", "src/c.ts")
    partition = ModulePartition(
        modules=tuple(
            ModuleInfo(id=module_id(m), name=m, file_count=1, code_lines=1) for m in ("core", "legacy")
        ),
        assignment={file_id(p): module_id("legacy" if p in legacy else "core") for p in tree},
        partition_reason="test",
    )
    step = StyleConsistencyStep()
    ctx = make_context(
        step,
        tmp=tmp_path,
        extra_inputs={"universal.files": universal, "metrics.loc": loc, "model.modules": partition},
    )
    result = step.run(ctx, step.Params(min_module_files=1))
    profile = result.artifacts["quality.style"]
    assert isinstance(profile, StyleProfile)
    deviations = {d.path: d.reasons for d in profile.deviations}
    assert deviations == {
        "src/b.ts": ("indent: tabs statt spaces",),
        "src/c.ts": ("indent_width: 4 statt 2", "line_endings: crlf statt lf"),
    }
    assert profile.languages[0].dominant == {"indent": "spaces", "indent_width": "2", "line_endings": "lf"}
    assert profile.module_consistency == {"module:core": 1.0, "module:legacy": 0.0}
    assert [(f.rule_id, f.entity_ids) for f in result.findings] == [("STD-003", ("module:legacy",))]


def test_dead_code_reports_unused_customer_entity_as_candidate(tmp_path: Path) -> None:
    step = DeadCodeStep()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    assert len(result.findings) == 1
    finding = result.findings[0]
    assert finding.rule_id == "MNT-001" and finding.is_candidate and finding.confidence == 0.5
    assert [o.path for o in finding.occurrences] == ["src/main/java/de/example/shop/customer/Customer.java"]


def test_quality_lint_view_lists_curated_findings_in_ranked_order(tmp_path: Path) -> None:
    step = QualityLintViewStep()
    ranked = load_fixture_artifacts("layered-java", ["findings.ranked_input"])["findings.ranked_input"]
    assert isinstance(ranked, FindingList)
    view = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["view.quality.lint"]
    assert isinstance(view, QualityLintView)
    assert view.mode == "baseline"
    assert view.curated_rule_fingerprints == tuple(
        f.fingerprint for f in ranked.findings if f.rule_id == "PAT-001"
    )


def test_care_view_combines_style_lint_and_process(tmp_path: Path) -> None:
    step = CareViewStep()
    view = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["view.care"]
    assert isinstance(view, CareView)
    style_fixture = load_fixture_artifacts("layered-java", ["quality.style"])["quality.style"]
    assert isinstance(style_fixture, StyleProfile)
    assert view.style_consistency == style_fixture.consistency
    assert view.lint_density_per_kloc is None  # fixture: no tool ran → not determinable, never 0
