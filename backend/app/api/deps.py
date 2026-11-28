"""FastAPI dependencies: backend access, optional static token auth (Abschnitt 16.2, later OIDC-capable),
artifact responses with ETag and immutable caching."""

import hmac
from typing import Annotated, Any

import orjson
from fastapi import Depends, Header, Request, Response
from pydantic import BaseModel

from app.api.problems import Problem
from app.bootstrap import Backend
from app.ports.metadata import AnalysisRecord

IMMUTABLE = "private, max-age=31536000, immutable"


class JsonResponse(Response):
    media_type = "application/json"

    def render(self, content: Any) -> bytes:
        return orjson.dumps(content)


def get_backend(request: Request) -> Backend:
    backend: Backend = request.app.state.backend
    return backend


BackendDep = Annotated[Backend, Depends(get_backend)]


def require_auth(request: Request, authorization: Annotated[str | None, Header()] = None) -> None:
    """Static bearer token via ``API_TOKEN`` (optional). Swap for an OIDC dependency later without touching routes."""
    token = request.app.state.backend.settings.api_token
    if not token:
        return
    expected = f"Bearer {token}"
    if authorization is None or not hmac.compare_digest(authorization, expected):
        raise Problem(401, "Unauthorized", "missing or invalid bearer token")


def analysis_or_404(backend: Backend, analysis_id: str) -> AnalysisRecord:
    return backend.metadata.analyses.get(analysis_id)


def require_succeeded(analysis: AnalysisRecord) -> None:
    if analysis.status != "succeeded":
        raise Problem(
            409,
            "Analysis not ready",
            f"analysis is {analysis.status}",
            extra={"analysisStatus": analysis.status},
        )


def model_json(model: BaseModel) -> Any:
    return model.model_dump(mode="json", by_alias=True)


def artifact_response(request: Request, model: BaseModel, content_hash: str) -> Response:
    """Pre-computed, immutable view models: ``ETag`` = content hash, 304 on ``If-None-Match``."""
    etag = f'"{content_hash}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": IMMUTABLE})
    return JsonResponse(model_json(model), headers={"ETag": etag, "Cache-Control": IMMUTABLE})
