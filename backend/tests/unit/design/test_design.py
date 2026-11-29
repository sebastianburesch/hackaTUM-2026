from app.domain.models.analysis import ClassDesignTable
from app.domain.models.parse import FunctionComplexityTable
from app.domain.models.syntax import Capability, SyntaxIndex
from app.steps.design import Cohesion, Concerns, DesignClasses, EntityLeak, GodClass, Responsibilities
from tests.support import load_fixture_artifacts, make_context


def test_cohesion_reports_independent_method_groups(tmp_path):
    step = Cohesion()
    result = step.run(make_context(step, tmp=tmp_path), step.Params(minimum_methods=2))
    finding = next(item for item in result.findings if item.rule_id == "DES-002")
    assert finding.fix and len(finding.fix.actions[0].groups) >= 2


def test_order_service_has_three_concerns(tmp_path):
    step = Concerns()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    finding = next(
        item for item in result.findings if any(ident.endswith(".OrderService") for ident in item.entity_ids)
    )
    assert finding.rule_id == "DES-003"
    assert len(finding.occurrences) >= 3


def test_god_class_uses_published_threshold_on_fixture_syntax(tmp_path):
    step = GodClass()
    artifacts = load_fixture_artifacts("layered-java", ("syntax.files", "complexity.functions"))
    syntax, table = artifacts["syntax.files"], artifacts["complexity.functions"]
    assert isinstance(syntax, SyntaxIndex)
    assert isinstance(table, FunctionComplexityTable)
    path = next(file.path for file in syntax.files if file.path.endswith("/PaymentService.java"))
    files = []
    for file in syntax.files:
        if file.path == path:
            functions = tuple(
                method.model_copy(
                    update={
                        "cognitive": 2,
                        "field_accesses": (method.name,),
                        "foreign_calls": (f"external.{method.name}", f"another.{method.name}"),
                    }
                )
                for method in file.functions
            )
            file = file.model_copy(
                update={
                    "functions": functions,
                    "capabilities": file.capabilities | {Capability.CALLS},
                }
            )
        files.append(file)
    high_complexity = FunctionComplexityTable(
        functions=tuple(
            row.model_copy(update={"ccn": 15}) if row.path == path else row for row in table.functions
        )
    )
    result = step.run(
        make_context(
            step,
            tmp=tmp_path,
            extra_inputs={
                "syntax.files": SyntaxIndex(files=tuple(files)),
                "complexity.functions": high_complexity,
            },
        ),
        step.Params(),
    )
    finding = next(item for item in result.findings if item.rule_id == "DES-001")
    assert finding.is_candidate and finding.confidence < 1


def test_responsibilities_reports_cross_module_imports(tmp_path):
    step = Responsibilities()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    assert result.metrics is not None
    assert any(row.value and row.metric_id == "foreign_modules" for row in result.metrics.rows)


def test_controller_persistence_type_leak(tmp_path):
    step = EntityLeak()
    result = step.run(make_context(step, tmp=tmp_path), step.Params())
    assert any(
        item.rule_id == "ARCH-009" and item.primary_span.path.endswith("/OrderController.java")
        for item in result.findings
    )


def test_design_class_table_carries_method_groups(tmp_path):
    step = DesignClasses()
    result = step.run(make_context(step, tmp=tmp_path), step.Params()).artifacts["design.classes"]
    assert isinstance(result, ClassDesignTable)
    assert any(item.lcom4_components for item in result.classes)
