"""After a successful run: persist findings (ranked), measures, snippets, summary and coverage into the DB
(Abschnitt 10). Everything persisted here is derived from artifacts; nothing is recomputed."""

from typing import Any

from app.bootstrap import Backend
from app.contracts.artifacts import Key
from app.domain.models.findings import FindingList, RankedFingerprints, SnippetSet
from app.domain.models.measures import MeasurePlan
from app.domain.models.report import Report
from app.domain.models.scores import ScoreSet
from app.pipeline.artifacts import RunArtifacts
from app.pipeline.runner import RunOutcome
from app.ports.services import DataSnapshotPort


def _load(artifacts: RunArtifacts, snapshot: str, key: str) -> Any:
    record = artifacts.lookup(snapshot, key)
    return artifacts.load(record) if record is not None else None


def persist_outcome(
    backend: Backend,
    analysis_id: str,
    head_snapshot: str,
    outcome: RunOutcome,
    data: DataSnapshotPort,
    missing_steps: tuple[str, ...],
) -> dict[str, Any]:
    artifacts = outcome.artifacts
    findings = _load(artifacts, head_snapshot, Key.FINDINGS_RANKED_INPUT) or _load(
        artifacts, head_snapshot, Key.FINDINGS_ALL
    )
    ranked_keys = _load(artifacts, head_snapshot, Key.REPORT_TOP_FINDINGS)
    plan = _load(artifacts, head_snapshot, Key.REPORT_PLAN)
    snippets = _load(artifacts, head_snapshot, Key.FINDINGS_SNIPPETS)
    report = _load(artifacts, head_snapshot, Key.REPORT)
    scores = _load(artifacts, head_snapshot, Key.SCORES)

    ranked: list[tuple[int, Any]] = []
    if isinstance(findings, FindingList):
        order: dict[str, int] = {}
        if isinstance(ranked_keys, RankedFingerprints):
            for entry in ranked_keys.fix_first:
                order.setdefault(entry.fingerprint, len(order))
                for bundled in entry.bundled:
                    order.setdefault(bundled, len(order))
        rest = sorted(
            (f for f in findings.findings if f.fingerprint not in order),
            key=lambda f: (-f.priority, f.fingerprint),
        )
        for finding in rest:
            order[finding.fingerprint] = len(order)
        by_fp = {f.fingerprint: f for f in findings.findings}
        ranked = [
            (rank + 1, by_fp[fp]) for fp, rank in sorted(order.items(), key=lambda kv: kv[1]) if fp in by_fp
        ]
    backend.metadata.findings.replace(analysis_id, ranked)
    if isinstance(plan, MeasurePlan):
        backend.metadata.measures.replace(analysis_id, [(i + 1, m) for i, m in enumerate(plan.measures)])
    if isinstance(snippets, SnippetSet):
        backend.metadata.snippets.put_many(analysis_id, snippets.snippets)

    summary: dict[str, Any] = {
        "head_snapshot": head_snapshot,
        "stubbed": bool(outcome.stubbed_keys),
        "findings": len(ranked),
    }
    if isinstance(report, Report):
        summary.update(
            grade=report.overall.grade.value,
            score=report.overall.score,
            capped=report.overall.capped,
            trend=report.overall.trend.model_dump(mode="json"),
            dimensions={d.dimension.value: d.grade.value if d.grade else None for d in report.dimensions},
            top_findings=list(report.top_findings),
        )
    elif isinstance(scores, ScoreSet):
        summary.update(grade=scores.overall.grade.value, score=scores.overall.score)
    coverage = {
        "notes": [n.model_dump(mode="json") for n in outcome.coverage_notes],
        "stubbed_keys": list(outcome.stubbed_keys),
        "missing_steps": list(missing_steps),
    }
    snapshots = [
        {
            "id": s.id,
            "source": s.source,
            "fetched_at": s.fetched_at.isoformat(),
            "content_hash": s.content_hash,
        }
        for s in data.used()
    ]
    backend.metadata.analyses.set_result(
        analysis_id,
        summary=summary,
        coverage=coverage,
        tool_versions=outcome.tool_versions,
        data_snapshots=snapshots,
    )
    return summary
