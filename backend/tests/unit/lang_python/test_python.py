from app.contracts.plugins import RepoIndex
from app.domain.models.common import Tier
from app.steps.lang_python import PythonPlugin
from tests.fixtures.repos.skeletons import PYTHON_HEXAGONAL


def test_python_hexagonal_edges_and_routes():
    plugin = PythonPlugin()
    sources = PYTHON_HEXAGONAL.commits[0].changes
    parsed = {
        path: plugin.parse(path, source.encode())
        for path, source in sources.items()
        if plugin.handles(path) and isinstance(source, str)
    }
    index = RepoIndex(
        commit_sha="1" * 40,
        paths=sources,
        syntax=parsed,
        config_texts={},
        languages={path: file.language for path, file in parsed.items()},
    )
    resolver = plugin.resolver(index)
    order = parsed["hexa/domain/order.py"]
    assert order.tier is Tier.PRECISE
    assert any(edge.target == "hexa/infrastructure/db.py" for edge in resolver.resolve(order))
    service = parsed["hexa/application/service.py"]
    assert any(edge.target == order.path for edge in resolver.resolve(service))
    api = parsed["hexa/adapters/api.py"]
    assert api.endpoints[0].route == "/api/orders/{}"
    assert api.http_calls[0].route == "/api/prices"
    assert api.signatures[0].is_endpoint
