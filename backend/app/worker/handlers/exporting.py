"""Generic export flow (backbone): load the ``Report`` – or compute the ``Comparison`` of two snapshots – and pass
it with theme and images to the module's renderer, store the file in the CAS. Renderers are module-owned
(EX-01…EX-03)."""

import json
from pathlib import Path

from app.contracts.artifacts import Key
from app.contracts.plugins import RenderAssets, Renderer
from app.domain.models.comparison import Comparison
from app.domain.models.report import Report
from app.domain.models.visual import ImageSet
from app.ports.metadata import JobRecord
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError

THEME_FILE = Path(__file__).resolve().parents[4] / "packages" / "design-tokens" / "dist" / "pptx-theme.json"


def load_theme() -> dict[str, object]:
    return dict(json.loads(THEME_FILE.read_text(encoding="utf-8"))) if THEME_FILE.exists() else {}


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
