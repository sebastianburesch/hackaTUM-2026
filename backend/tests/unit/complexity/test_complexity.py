import hashlib
from pathlib import Path

from app.adapters.tools.recorded import RecordedToolRunner
from app.domain.models.analysis import CloneIndex, NearDuplicateIndex, RiskProfiles
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile
from app.domain.models.parse import FunctionComplexityTable, UniversalIndex
from app.domain.models.views import QualityComplexityView
from app.ports.tools import ToolName
from app.steps.complexity import ComplexityFindings, ExactDuplicates, NearDuplicates, Profile, QualityView
from tests.fixtures.repos.layered_java import SPEC
from tests.support import load_fixture_artifacts, make_context


def test_profiles_preserve_relative_code_weights(tmp_path):
    step = Profile()
    output = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["complexity.profile"]
    assert isinstance(output, RiskProfiles)
    profile = next(
        item for item in output.profiles if item.metric_id == "unit_complexity" and item.entity_id == "repo:"
    )
    assert [bucket.label for bucket in profile.buckets] == ["1-10", "11-20", "21-50", ">50"]
    assert sum(bucket.code_lines for bucket in profile.buckets) == 142
    assert profile.buckets[0].share == 1


def test_complexity_findings_group_functions_by_file(tmp_path):
    step = ComplexityFindings()
    original = load_fixture_artifacts("layered-java", ("complexity.functions",))["complexity.functions"]
    assert isinstance(original, FunctionComplexityTable)
    first = next(row.path for row in original.functions if row.path.endswith("/PaymentService.java"))
    stressed = FunctionComplexityTable(
        functions=tuple(
            row.model_copy(update={"ccn": 25, "nloc": 100}) if row.path == first else row
            for row in original.functions
        )
    )
    ctx = make_context(step, tmp=tmp_path, extra_inputs={"complexity.functions": stressed})
    result = step.run(ctx, step.Params())
    matching = [finding for finding in result.findings if finding.primary_span.path == first]
    assert len(matching) == 1
    assert matching[0].rule_id == "CPX-001"
    assert len(matching[0].occurrences) > 1


def test_exact_clone_replays_pinned_tool_output(tmp_path):
    class ReportTool(RecordedToolRunner):
        def run(self, inv):
            output = super().run(inv)
            destination = inv.cwd / "reports" / "jscpd-report.json"
            destination.parent.mkdir()
            destination.write_bytes(output.stdout)
            return output

    tool = ReportTool(
        Path(__file__).with_name("recordings"), {ToolName.JSCPD: "5.4.3"}, {ToolName.JSCPD: "layered-java"}
    )
    source = next(
        source.encode()
        for commit in SPEC.commits
        for path, source in commit.changes.items()
        if path.endswith("PaymentController.java") and isinstance(source, str)
    )
    files = []
    root = tmp_path / "checkout"
    root.mkdir()
    for path in ("PaymentController.java", "PaymentControllerCopy.java"):
        (root / path).write_bytes(source)
        files.append(
            InventoryFile(
                path=path,
                blob=hashlib.sha1(source).hexdigest(),
                size=len(source),
                file_class=FileClass.SOURCE,
                language="java",
            )
        )
    step = ExactDuplicates()
    ctx = make_context(
        step,
        tmp=tmp_path,
        workdir=root,
        tools=tool,
        extra_inputs={"inventory.files": FileInventory(files=tuple(files))},
    )
    result = step.run(ctx, step.Params())
    index = result.artifacts["duplication.clones"]
    assert isinstance(index, CloneIndex)
    assert len(index.clones) == 1
    assert {span.path for span in index.clones[0].instances} == {item.path for item in files}
    assert result.findings[0].rule_id == "DUP-001"


def test_near_duplicate_uses_function_signatures(tmp_path):
    step = NearDuplicates()
    original = load_fixture_artifacts("layered-java", ("universal.files",))["universal.files"]
    assert isinstance(original, UniversalIndex)
    source = next(file for file in original.files if file.functions)
    duplicated = source.model_copy(update={"path": "zz-copy.java"})
    inputs = UniversalIndex(files=(source, duplicated), minhash_permutations=original.minhash_permutations)
    ctx = make_context(step, tmp=tmp_path, extra_inputs={"universal.files": inputs})
    result = step.run(ctx, step.Params()).artifacts["duplication.near"]
    assert isinstance(result, NearDuplicateIndex)
    assert any(pair.b.path == "zz-copy.java" and pair.jaccard == 1 for pair in result.pairs)


def test_quality_view_exposes_profiles_and_duplication(tmp_path):
    step = QualityView()
    view = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["view.quality.complexity"]
    assert isinstance(view, QualityComplexityView)
    assert view.profiles and view.duplicated_line_share is not None
