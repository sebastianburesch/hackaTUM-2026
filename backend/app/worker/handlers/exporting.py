"""Generic export flow (backbone): load the ``Report`` – or compute the ``Comparison`` of two snapshots – and pass
it with theme and images to the module's renderer, store the file in the CAS. Renderers are module-owned
(EX-01…EX-03)."""

import json
from pathlib import Path
from typing import Any

import structlog

from app.contracts.artifacts import Key
from app.contracts.plugins import RenderAssets, Renderer
from app.domain.models.comparison import Comparison
from app.domain.models.report import Report
from app.domain.models.visual import ImageSet
from app.ports.metadata import JobRecord
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError

log = structlog.get_logger("export")

_BACKEND = Path(__file__).resolve().parents[3]
TOKEN_FILES = (
    _BACKEND.parent / "packages" / "design-tokens" / "tokens.json",  # local checkout
    Path("/app/design-tokens/tokens.json"),  # container image (COPY in backend/docker/Dockerfile.in)
)


def theme_from_tokens(tokens: dict[str, Any]) -> dict[str, object]:
    """Same mapping as ``packages/design-tokens/build.mjs`` writes to ``dist/pptx-theme.json``: light colours as
    opaque ``#RRGGBB``, the UI font and the text sizes in px."""
    light: dict[str, str] = tokens["color"]["light"]
    return {
        "colors": {k: v[:7].upper() for k, v in sorted(light.items())},
        "fonts": {"sans": "Inter", "mono": "Consolas"},
        "sizes": {
            k: float(str(t["size"]).removesuffix("rem")) * 16 for k, t in tokens["font"]["text"].items()
        },
    }


def load_theme() -> dict[str, object]:
    """The design tokens of the UI for the exports. Without them every export falls back to unstyled defaults,
    so a missing token file is an error in the logs (the export still renders)."""
    for path in TOKEN_FILES:
        if path.exists():
            return theme_from_tokens(json.loads(path.read_text(encoding="utf-8")))
    log.error("design_tokens_missing", searched=[str(p) for p in TOKEN_FILES])
    return {}


def comparison_of(job: JobRecord, env: HandlerEnv) -> Comparison:
    """The comparison of the two snapshots named in the export job (computed, never stored)."""
    analysis = env.backend.metadata.analyses.get(str(job.payload["analysis_id"]))
    try:
        return env.backend.compare.compare(
            analysis, str(job.payload["base_sha"]), str(job.payload["head_sha"])
        )
    except ValueError as exc:
        raise PermanentJobError(str(exc), "invalid_comparison") from exc


def run_export(job: JobRecord, env: HandlerEnv, renderers: tuple[Renderer, ...]) -> HandlerResult:
    backend = env.backend
    meta = backend.metadata
    export_id = str(job.payload["export_id"])
    export_type = str(job.payload["type"])
    renderer = next((r for r in renderers if r.type == export_type), None)
    if renderer is None:
        meta.exports.set_result(export_id, "failed", None)
        raise PermanentJobError(f"no renderer for {export_type!r} yet", "not_implemented")
    meta.exports.set_result(export_id, "running", None)
    images: dict[str, bytes] = {}
    model: Report | Comparison
    analysis = meta.analyses.get(str(job.payload["analysis_id"]))
    if job.payload.get("base_sha") and job.payload.get("head_sha"):
        model = comparison_of(job, env)
    else:
        model = backend.artifacts.get(analysis, Key.REPORT, Report)
        image_set = backend.artifacts.maybe(analysis, Key.VIEW_IMAGES, ImageSet)
        if image_set is not None:
            for image in image_set.images:
                images[image.id] = backend.artifacts.raw(analysis, image.artifact_key)[0]
    workspace = backend.workspace(job.id, None)
    try:
        assets = RenderAssets(theme=load_theme(), images=images)
        result = renderer.render(model, assets, workspace.out)
        blob = backend.store.put(result.path.read_bytes(), result.media_type)
    finally:
        workspace.cleanup()
    meta.exports.set_result(export_id, "succeeded", blob.path)
    return HandlerResult("succeeded", {"export_id": export_id, "content_hash": blob.content_hash})
