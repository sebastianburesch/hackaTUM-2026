"""FastAPI plumbing: backend access, optional static token auth (Abschnitt 16.2, later OIDC-capable), artifact
responses with ETag and immutable caching, errors as RFC 9457 Problem Details."""

import hmac
from typing import Annotated, Any

import orjson
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.bootstrap import Backend
from app.ports.metadata import AnalysisRecord, Conflict, NotFound
from app.services.analyses import ValidationFailed

IMMUTABLE = "private, max-age=31536000, immutable"
PROBLEM_JSON = "application/problem+json"


class Problem(Exception):
    def __init__(
        self,
        status: int,
        title: str,
        detail: str | None = None,
        type_: str = "about:blank",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail or title)
        self.status = status
        self.title = title
        self.detail = detail
        self.type = type_
        self.extra = extra or {}


def problem_response(
    request: Request,
    status: int,
    title: str,
    detail: str | None = None,
    type_: str = "about:blank",
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": type_,
        "title": title,
        "status": status,
        "instance": str(request.url.path),
    }
    if detail:
        body["detail"] = detail
    body.update(extra or {})
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


def install_problem_handlers(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    async def _problem(request: Request, exc: Problem) -> JSONResponse:
        return problem_response(request, exc.status, exc.title, exc.detail, exc.type, exc.extra)

    @app.exception_handler(NotFound)
    async def _not_found(request: Request, exc: NotFound) -> JSONResponse:
        return problem_response(request, 404, "Not Found", str(exc))

    @app.exception_handler(Conflict)
    async def _conflict(request: Request, exc: Conflict) -> JSONResponse:
        return problem_response(request, 409, "Conflict", str(exc))

    @app.exception_handler(ValidationFailed)
    async def _invalid(request: Request, exc: ValidationFailed) -> JSONResponse:
        return problem_response(
            request,
            422,
            "Validation failed",
            str(exc),
            extra={"errors": [{"field": exc.field_name, "message": str(exc)}]},
        )

    @app.exception_handler(RequestValidationError)
    async def _request_invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"field": ".".join(str(p) for p in e.get("loc", ())), "message": e.get("msg", "")}
            for e in exc.errors()
        ]
        return problem_response(
            request, 422, "Validation failed", "request does not match the schema", extra={"errors": errors}
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return problem_response(request, exc.status_code, str(exc.detail))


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
