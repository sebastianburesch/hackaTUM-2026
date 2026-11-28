import pytest

from app.contracts.plugins import RepoIndex
from app.domain.models.common import Tier
from app.steps.lang_go import GoPlugin
from tests.fixtures.repos.skeletons import GO_MODULES

pytest.importorskip("tree_sitter_language_pack")


def test_go_modules_resolves_package_and_extracts_handler():
    plugin = GoPlugin()
    sources = GO_MODULES.commits[0].changes
    parsed = {
        path: plugin.parse(path, source.encode())
        for path, source in sources.items()
        if plugin.handles(path) and isinstance(source, str)
    }
    index = RepoIndex(
        commit_sha="1" * 40,
        paths=sources,
        syntax=parsed,
        languages=dict.fromkeys(parsed, "go"),
        config_texts={path: text for path, text in sources.items() if isinstance(text, str)},
    )
    main = parsed["cmd/server/main.go"]
    assert main.tier is Tier.PRECISE
    result = plugin.resolver(index).resolve(main)
    assert any(edge.target_kind == "dir" and edge.target == "internal/orders" for edge in result)
    assert main.endpoints[0].route == "/api/orders"
    assert main.endpoints[0].handler == "orders.List"
