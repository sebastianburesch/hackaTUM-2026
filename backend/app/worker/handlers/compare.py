"""Worker handler ``compare`` – owned by BE-26. The shell builds the context and stores the result; the logic is
``app.comparison.compare``."""

from app.comparison import ComparisonContext, compare
from app.domain.determinism import step_seed
from app.pipeline.artifacts import StoredAnalysisReader
from app.ports.artifacts import MissingArtifact
from app.ports.metadata import JobRecord
from app.services.reads import head_snapshot_of
from app.worker.context import HandlerEnv, HandlerResult, PermanentJobError


def handle(job: JobRecord, env: HandlerEnv) -> HandlerResult:
    backend = env.backend
    meta = backend.metadata
    comparison = meta.comparisons.get(str(job.payload["comparison_id"]))
    base = meta.analyses.get(comparison.base_analysis_id)
    head = meta.analyses.get(comparison.head_analysis_id)
    if base.status != "succeeded" or head.status != "succeeded":
        meta.comparisons.set_result(comparison.id, "failed", None, {"error": "dependency_failed"})
        raise PermanentJobError("both analyses must have succeeded", "dependency_failed")
    meta.comparisons.set_result(comparison.id, "running", None, None)
    repo = meta.projects.repository_by_id(head.repository_id) if head.repository_id else None
    git = backend.git(backend.mirrors.path_for(backend.mirror_source(repo))) if repo is not None else None
    ctx = ComparisonContext(
        base=StoredAnalysisReader(meta.artifacts, backend.store, base.id, head_snapshot_of(base)),
        head=StoredAnalysisReader(meta.artifacts, backend.store, head.id, head_snapshot_of(head)),
        base_analysis_id=base.id,
        head_analysis_id=head.id,
        git=git,
        links=backend.links({"": repo} if repo is not None else {}),
        preset=comparison.preset,
        seed=step_seed(f"compare:{base.id}:{head.id}"),
    )
    try:
        result = compare(ctx)
    except NotImplementedError as exc:
        meta.comparisons.set_result(comparison.id, "failed", None, {"error": "not_implemented"})
        raise PermanentJobError(str(exc), "not_implemented") from exc
    except MissingArtifact as exc:
        # e.g. no ``scores`` on one side: permanent, the comparison must not stay "running"
        meta.comparisons.set_result(
            comparison.id, "failed", None, {"error": "missing_artifact", "detail": str(exc)}
        )
        raise PermanentJobError(str(exc), "missing_artifact") from exc
    meta.comparisons.set_result(
        comparison.id, "succeeded", result.verdict.kind, result.model_dump(mode="json", by_alias=True)
    )
    return HandlerResult("succeeded", {"comparison_id": comparison.id})
