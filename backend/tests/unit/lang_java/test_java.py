import pytest

from app.contracts.plugins import RepoIndex
from app.domain.models.common import Tier
from app.domain.models.parse import ResolutionStatus
from app.steps.lang_java import JavaPlugin
from tests.fixtures.repos.fullstack import SPECS
from tests.fixtures.repos.layered_java import SPEC

pytest.importorskip("tree_sitter_language_pack")


def parse_fixture(spec):
    plugin = JavaPlugin()
    data = {
        path: value.encode()
        for commit in spec.commits
        for path, value in commit.changes.items()
        if path.endswith(".java") and isinstance(value, str)
    }
    files = {
        path: plugin.parse(path, content).model_copy(update={"is_test": "/test/" in path})
        for path, content in data.items()
    }
    return plugin, files


def test_layered_java_resolution_and_method_facts():
    plugin, files = parse_fixture(SPEC)
    index = RepoIndex(
        commit_sha="1" * 40,
        paths=files,
        syntax=files,
        languages=dict.fromkeys(files, "java"),
        config_texts={},
    )
    resolver = plugin.resolver(index)
    order_controller = next(file for path, file in files.items() if path.endswith("/OrderController.java"))
    order_service = next(file for path, file in files.items() if path.endswith("/OrderService.java"))
    edges = tuple(
        edge for edge in resolver.resolve(order_controller) if edge.status is ResolutionStatus.RESOLVED
    )
    assert order_controller.tier is Tier.PRECISE
    assert any(edge.target == order_service.path and edge.kind == "same_package" for edge in edges)
    assert order_controller.endpoints[0].route == "/api/orders/{}"
    assert order_controller.signatures[0].is_endpoint
    assert order_controller.signatures[0].return_type == "Order"
    place = next(function for function in order_service.functions if function.name == "place")
    assert place.cognitive == 1
    assert set(place.field_accesses) >= {"inventory", "kafka", "restTemplate"}
    assert order_service.http_calls[0].route == "/check"
    assert order_service.messages[0].topic == "orders.placed"


def test_fullstack_java_endpoints_and_topics():
    _, files = parse_fixture(next(spec for spec in SPECS if spec.name == "fullstack-backend"))
    assert {e.route for file in files.values() for e in file.endpoints} >= {"/api/owners", "/api/owners/{}"}
    assert {(m.direction, m.topic) for file in files.values() for m in file.messages} >= {
        ("produce", "owners.created"),
        ("consume", "owners.created"),
    }
