"""FastAPI application (Abschnitt 16): prefix ``/api/v1``, RFC 9457 errors, gzip > 1 KB, CORS for the frontend
origin, the Vite dev server and the VS Code extension (no origin). ``uvicorn app.api.main:app``."""

from typing import Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.utils import get_openapi
from pydantic.json_schema import models_json_schema

from app.api.deps import require_auth
from app.api.problems import install_problem_handlers
from app.api.routers import analyses, operations, projects
from app.bootstrap import Backend, build_backend
from app.contracts.artifacts import ARTIFACT_TYPES
from app.domain.models.common import PRODUCT_NAME, BinaryArtifact
from app.logging_setup import configure_logging
from app.settings import load_settings

API_PREFIX = "/api/v1"


def create_app(backend: Backend | None = None) -> FastAPI:
    if backend is None:
        settings = load_settings()
        configure_logging(settings.log_level)
        backend = build_backend(settings)
    app = FastAPI(
        title=f"{PRODUCT_NAME} API",
        version=backend.config.pipeline_version,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
    )
    app.state.backend = backend
    install_problem_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(backend.settings.cors_origins),
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "If-None-Match"],
        expose_headers=["ETag"],
    )
    secured = [Depends(require_auth)]
    app.include_router(operations.public, prefix=API_PREFIX)
    app.include_router(projects.router, prefix=API_PREFIX, dependencies=secured)
    app.include_router(analyses.router, prefix=API_PREFIX, dependencies=secured)
    app.include_router(operations.router, prefix=API_PREFIX, dependencies=secured)
    install_artifact_schemas(app)
    return app


def install_artifact_schemas(app: FastAPI) -> None:
    """Add every artifact/view-model type of the catalog to ``components.schemas`` (camelCase), so the generated
    TypeScript client knows the pre-computed views served by ``/views/{key}`` (Abschnitt 14.3, 16.2)."""

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        models = sorted(
            {t for t in ARTIFACT_TYPES.values() if t is not BinaryArtifact}, key=lambda t: t.__name__
        )
        _, defs = models_json_schema(
            [(m, "serialization") for m in models], by_alias=True, ref_template="#/components/schemas/{model}"
        )
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, definition in defs.get("$defs", {}).items():
            components.setdefault(name, definition)
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]


def __getattr__(name: str) -> FastAPI:
    """Lazy ``app`` for uvicorn so importing this module (e.g. for the OpenAPI export) builds nothing."""
    if name == "app":
        application = create_app()
        globals()["app"] = application
        return application
    raise AttributeError(name)
