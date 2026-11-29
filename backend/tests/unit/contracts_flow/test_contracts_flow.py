"""BE-19 · one targeted test per step (Abschnitt 0.5) against the ``fullstack-*`` and ``layered-java`` fixtures."""

import dataclasses
from pathlib import Path

from app.domain.models.analysis import DataFlowSet
from app.domain.models.common import LineSpan
from app.domain.models.contracts import ContractIndex, InfraIndex, MessageRef, SpecEndpoints
from app.domain.models.syntax import SyntaxIndex
from app.domain.models.views import DataflowView
from app.pipeline.context import AnalysisRef
from app.pipeline.step import StepParams
from app.steps.contracts_flow.analyze import AnalyzeContractsStep, ContractsParams
from app.steps.contracts_flow.dataflow import DataflowStep, DataflowViewStep, FlowParams
from app.steps.contracts_flow.matching import ModelContractsStep
from app.steps.contracts_flow.specs import InfraParams, OpenApiParams, ParseInfraStep, ParseOpenApiStep
from tests.fixtures.repos.fullstack import SPECS
from tests.support import load_fixture_artifacts, make_context

SYSTEM_PARTS = (
    ("backend", "a-backend", "660f9972e9082a2694a3c4937ac73397183e9af5"),
    ("frontend", "a-frontend", "0176639030cdda526e8f3a667710e4b3e405cba6"),
)
LISTENER = "backend/src/main/java/de/example/petshop/owner/OwnerListener.java"
API = "frontend/src/app/owners/owner-api.service.ts"


def checkout(tmp: Path, spec_index: int) -> Path:
    root = tmp / "checkout"
    for commit in SPECS[spec_index].commits:
        for path, content in commit.changes.items():
            assert isinstance(content, str)
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(content)
    return root


def system_syntax() -> SyntaxIndex:
    """The system fixture plus the Kafka consumer the real Java plugin extracts (``@KafkaListener``)."""
    syntax = load_fixture_artifacts("fullstack-system", ["syntax.files"])["syntax.files"]
    assert isinstance(syntax, SyntaxIndex)
    consumer = MessageRef(
        direction="consume",
        topic="owners.created",
        raw='"owners.created"',
        span=LineSpan(start_line=8, end_line=8),
        technology="kafka",
    )
    return SyntaxIndex(
        files=tuple(
            f.model_copy(update={"messages": (consumer,)}) if f.path == LISTENER else f for f in syntax.files
        )
    )


def system_ctx(step, tmp: Path, extra=None):  # type: ignore[no-untyped-def]
    ctx = make_context(step, "fullstack-system", tmp=tmp, extra_inputs=extra)
    analysis = AnalysisRef(
        id="test",
        kind="system",
        project_id="p",
        repo_key="",
        head_sha="0" * 64,
        config_hash="0" * 64,
        system_parts=SYSTEM_PARTS,
    )
    return dataclasses.replace(ctx, analysis=analysis)


def system_index(tmp: Path) -> ContractIndex:
    step = ModelContractsStep()
    ctx = system_ctx(step, tmp, {"syntax.files": system_syntax()})
    index = step.run(ctx, StepParams()).artifacts["contracts.index"]
    assert isinstance(index, ContractIndex)
    return index


def test_parse_openapi_and_infra_read_the_backend_repo(tmp_path: Path) -> None:
    root = checkout(tmp_path, 0)
    step = ParseOpenApiStep()
    ctx = make_context(step, "fullstack-backend", workdir=root, tmp=tmp_path / "a")
    specs = step.run(ctx, OpenApiParams()).artifacts["contracts.specs"]
    assert isinstance(specs, SpecEndpoints)
    assert [(e.method, e.route, e.operation_id, e.implemented_by) for e in specs.endpoints] == [
        ("GET", "/api/owners/{}/visits", "visitsOfOwner", None)
    ]
    assert specs.files[0].external_refs_skipped == 1  # counted, never fetched
    assert specs.endpoints[0].spec_span.start_line == 9

    infra_step = ParseInfraStep()
    ctx = make_context(infra_step, "fullstack-backend", workdir=root, tmp=tmp_path / "b")
    infra = infra_step.run(ctx, InfraParams()).artifacts["infra.services"]
    assert isinstance(infra, InfraIndex)
    assert [(s.name, s.kind, s.image, s.ports) for s in infra.services] == [
        ("backend", "compose", "petshop/backend:2.0.0", (8080,)),
        ("frontend", "compose", "petshop/frontend:2.0.0", ()),
    ]
    assert [(u.url, u.host, u.key, u.source.start_line) for u in infra.urls] == [
        ("http://backend:8080/api", "backend", "API_URL", 9)
    ]


def test_model_contracts_matches_the_fullstack_system(tmp_path: Path) -> None:
    index = system_index(tmp_path)
    calls = {c.id: c.route for c in index.calls}
    matched = sorted((calls[m.call_id], m.endpoint_id, m.via) for m in index.matches)
    assert matched == [
        ("/api/owners", "endpoint:GET:/api/owners", "exact"),
        ("/api/owners/{}", "endpoint:GET:/api/owners/{}", "exact"),
        # the OpenAPI-only endpoint, reached through the base-URL variable
        ("{*}/api/owners/{}/visits", "endpoint:GET:/api/owners/{}/visits", "suffix"),
    ]
    assert [calls[c] for c in index.broken_calls] == ["/api/vets"]
    assert index.orphan_endpoints == ("endpoint:POST:/api/owners",)
    topics = {t.name: (len(t.producers), len(t.consumers)) for t in index.topics}
    assert topics == {"owners.created": (1, 1), "visits.booked": (1, 0)}
    assert {(e.kind.value, e.source, e.target) for e in index.edges} >= {
        ("http", f"file:{API}", "file:backend/src/main/java/de/example/petshop/owner/OwnerController.java")
    }
    assert all(c.span.repo == c.span.path.split("/")[0] for c in index.calls)


def test_analyze_contracts_reports_con001_to_003(tmp_path: Path) -> None:
    index = system_index(tmp_path / "idx")
    step = AnalyzeContractsStep()
    # as one repository: the broken call is CON-001, the uncalled POST is CON-002
    repo_ctx = make_context(
        step, "fullstack-backend", tmp=tmp_path / "r", extra_inputs={"contracts.index": index}
    )
    found = step.run(repo_ctx, ContractsParams())
    assert sorted((f.rule_id, f.entity_ids) for f in found.findings) == [
        ("CON-001", (f"file:{API}",)),
        (
            "CON-002",
            (
                "endpoint:POST:/api/owners",
                "file:backend/src/main/java/de/example/petshop/owner/OwnerController.java",
            ),
        ),
        ("CON-003", ("topic:visits.booked",)),
    ]
    con001 = next(f for f in found.findings if f.rule_id == "CON-001")
    assert con001.title == "Call without a matching endpoint: GET /api/vets"
    assert found.metrics is not None and found.metrics.repo_value("contracts.match_rate") == 0.75
    # as a system: the cross-repo break belongs to SYS-001 (BE-27), orphans are grouped per repo by BE-27
    sys_found = step.run(system_ctx(step, tmp_path / "s", {"contracts.index": index}), ContractsParams())
    assert [f.rule_id for f in sys_found.findings] == ["CON-003"]


def test_repeated_broken_call_in_one_file_is_one_finding(tmp_path: Path) -> None:
    """Artemis regression: a client file that calls the same missing endpoint twice must not produce two CON-001
    findings with the same fingerprint (FindingBuildError) but one finding with both call sites."""
    index = system_index(tmp_path / "idx")
    broken = next(c for c in index.calls if c.id in index.broken_calls)
    line = broken.span.end_line + 5
    second = broken.model_copy(
        update={
            "id": f"{broken.id}#2",
            "span": broken.span.model_copy(update={"start_line": line, "end_line": line}),
        }
    )
    index = index.model_copy(
        update={"calls": (*index.calls, second), "broken_calls": (*index.broken_calls, second.id)}
    )
    step = AnalyzeContractsStep()
    ctx = make_context(step, "fullstack-backend", tmp=tmp_path / "r", extra_inputs={"contracts.index": index})
    found = step.run(ctx, ContractsParams())
    con001 = [f for f in found.findings if f.rule_id == "CON-001"]
    assert len(con001) == 1
    assert sorted(o.start_line for o in con001[0].occurrences) == sorted({broken.span.start_line, line})


def test_dataflow_follows_entities_to_the_ui(tmp_path: Path) -> None:
    step = DataflowStep()
    flows = step.run(make_context(step, "layered-java", tmp=tmp_path / "lj"), FlowParams()).artifacts[
        "contracts.dataflow"
    ]
    assert isinstance(flows, DataFlowSet)
    order = next(f for f in flows.flows if f.entity_name == "Order")
    layers = {layer.layer: layer.files for layer in order.layers}
    shop = "src/main/java/de/example/shop/"
    assert layers["repository"] == (shop + "order/OrderRepository.java",)
    assert {shop + "order/OrderService.java", shop + "payment/PaymentService.java"} <= set(layers["service"])
    assert layers["resource"] == (shop + "order/OrderController.java",)
    assert order.endpoints == ("endpoint:GET:/api/orders/{}",)

    # system: an entity in the backend reaches the Angular component through the HTTP contract
    syntax = system_syntax()
    dto = "backend/src/main/java/de/example/petshop/owner/OwnerDto.java"
    entity_syntax = SyntaxIndex(
        files=tuple(
            f.model_copy(
                update={"types": tuple(t.model_copy(update={"annotations": ("Entity",)}) for t in f.types)}
            )
            if f.path == dto
            else f
            for f in syntax.files
        )
    )
    index = system_index(tmp_path / "idx")
    ctx = system_ctx(step, tmp_path / "sys", {"syntax.files": entity_syntax, "contracts.index": index})
    system_flows = step.run(ctx, FlowParams()).artifacts["contracts.dataflow"]
    assert isinstance(system_flows, DataFlowSet)
    owner = system_flows.flows[0]
    layers = {layer.layer: layer.files for layer in owner.layers}
    assert layers["client"] == (API,)
    assert layers["ui"] == ("frontend/src/app/owners/owner-list.component.ts",)
    assert owner.layer_edges["resource->client"] == 2

    view_step = DataflowViewStep()
    view_ctx = system_ctx(
        view_step, tmp_path / "view", {"contracts.dataflow": system_flows, "contracts.index": index}
    )
    view = view_step.run(view_ctx, StepParams()).artifacts["view.dataflow"]
    assert isinstance(view, DataflowView)
    assert view.flows[0].layers["ui"] == ("frontend/src/app/owners/owner-list.component.ts",)
    assert {e.id for e in view.flows[0].endpoints} == {
        "endpoint:GET:/api/owners",
        "endpoint:GET:/api/owners/{}",
        "endpoint:POST:/api/owners",
    }
