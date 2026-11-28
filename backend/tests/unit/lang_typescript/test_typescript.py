import pytest

from app.contracts.plugins import RepoIndex
from app.domain.models.parse import ResolutionStatus
from app.steps.lang_typescript import TypeScriptPlugin
from tests.fixtures.repos.fullstack import SPECS
from tests.fixtures.repos.skeletons import TS_FEATURE_SLICED

pytest.importorskip("tree_sitter_language_pack")


def test_feature_sliced_import_resolution():
    plugin = TypeScriptPlugin()
    sources = TS_FEATURE_SLICED.commits[0].changes
    parsed = {
        path: plugin.parse(path, source.encode())
        for path, source in sources.items()
        if plugin.handles(path) and isinstance(source, str)
    }
    index = RepoIndex(
        commit_sha="1" * 40,
        paths=sources,
        syntax=parsed,
        languages={path: file.language for path, file in parsed.items()},
        config_texts={path: source for path, source in sources.items() if isinstance(source, str)},
    )
    resolver = plugin.resolver(index)
    cart = resolver.resolve(parsed["src/features/cart/index.ts"])
    assert {(edge.target, edge.method) for edge in cart if edge.target} == {
        ("src/shared/format.ts", "tsconfig_paths"),
        ("src/features/catalog/model.ts", "relative"),
        ("packages/ui-kit/index.ts", "workspace"),
    }
    assert next(e for e in cart if e.target == "src/features/catalog/model.ts").type_only
    assert next(e for e in cart if e.target is None).status is ResolutionStatus.UNRESOLVED_ASSET
    assert len(resolver.resolve(parsed["src/features/catalog/list.ts"])) == 3
    assert parsed["src/features/catalog/list.ts"].omitted_imports == 1
    assert parsed["src/features/catalog/types.d.ts"].imports[0].type_only


def test_fullstack_client_routes_and_rxjs():
    plugin = TypeScriptPlugin()
    spec = next(spec for spec in SPECS if spec.name == "fullstack-frontend")
    files = [
        plugin.parse(path, source.encode())
        for commit in spec.commits
        for path, source in commit.changes.items()
        if plugin.handles(path) and isinstance(source, str)
    ]
    routes = {call.route for file in files for call in file.http_calls}
    assert {"/api/owners", "/api/owners/{}", "/api/vets"} <= routes
    assert any(route.startswith("{*}") for route in routes)
    assert any(file.raw_facts.get("rxjs_unmanaged_subscriptions") for file in files)
