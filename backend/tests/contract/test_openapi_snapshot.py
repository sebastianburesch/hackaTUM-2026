"""OpenAPI snapshot (Abschnitt 16.2, 20): the committed schema in packages/api-client is the API contract.
Any API change must regenerate it (`make api-client`) so frontend and VS Code extension stay type-safe."""

import json

from app.api.export_openapi import openapi_schema
from tests.support import BACKEND_DIR

SNAPSHOT = BACKEND_DIR.parent / "packages" / "api-client" / "openapi.json"


def test_openapi_matches_committed_snapshot() -> None:
    committed = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    current = json.loads(json.dumps(openapi_schema(), sort_keys=True, ensure_ascii=False))
    assert current == committed, "OpenAPI changed – run `make api-client` and commit packages/api-client"


def test_every_catalog_type_is_in_the_schema() -> None:
    from app.contracts.artifacts import ARTIFACT_CATALOG

    schemas = openapi_schema()["components"]
    assert isinstance(schemas, dict)
    names = set(schemas["schemas"])
    missing = sorted({spec.type.__name__ for spec in ARTIFACT_CATALOG.values() if not spec.is_binary} - names)
    assert not missing, f"artifact types missing from OpenAPI: {missing}"
