"""``analyze.coverage_import`` (BE-17, optional, off by default): imported line coverage from the public Codecov API.

Accepted only if the report belongs to the analysed commit or to one of the ``max_commits_behind`` commits before it
(first-parent order of ``history.commits``). Responses go through ``ctx.data`` (snapshotted once per analysis →
deterministic). Source and commit are kept: the metrics carry ``imported_commits_behind``; the view resolves the
commit SHA from the history."""

import json
from typing import ClassVar

from pydantic import BaseModel, Field

from app.contracts.stages import Scope, Stage
from app.domain.models.history import CommitLog
from app.domain.repo_url import InvalidRepoUrl, parse_repo_url
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.services import DataUnavailable
from app.steps.testing._common import REPO, metric_table, note, r6

SERVICES = {"github.com": "github", "gitlab.com": "gitlab", "bitbucket.org": "bitbucket"}
SOURCE = "codecov"


class CodecovQuery(BaseModel):
    service: str
    owner: str
    repo: str
    sha: str


class CoverageImportParams(StepParams):
    max_commits_behind: int = Field(default=5, ge=0, le=50)


def candidate_commits(log: CommitLog | None, head: str, limit: int) -> list[str]:
    """HEAD and up to ``limit`` commits before it (newest first)."""
    shas = [head]
    if log is not None:
        shas += [c.sha for c in log.commits if c.sha != head][:limit]
    return shas[: limit + 1]


@register_step
class CoverageImportStep(PipelineStep):
    id: ClassVar[str] = "analyze.coverage_import"
    module_id: ClassVar[str] = "be-17"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("tests.inventory",)
    optional_requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.coverage_import",)
    optional: ClassVar[bool] = True
    Params: ClassVar[type[StepParams]] = CoverageImportParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, CoverageImportParams)
        url = ctx.analysis.repo_url
        if not url:
            return StepResult(coverage=note(self, "not_applicable", "keine Repository-URL (lokale Quelle)"))
        try:
            repo = parse_repo_url(url, frozenset(SERVICES))
        except InvalidRepoUrl:
            return StepResult(
                coverage=note(self, "not_applicable", "Host wird von Codecov nicht unterstützt")
            )
        service = SERVICES.get(repo.host)
        if service is None:
            return StepResult(
                coverage=note(self, "not_applicable", f"Host {repo.host} wird von Codecov nicht unterstützt")
            )
        log = ctx.inputs.maybe("history.commits", CommitLog)
        for behind, sha in enumerate(
            candidate_commits(log, ctx.analysis.head_sha, params.max_commits_behind)
        ):
            try:
                snapshot = ctx.data.get(
                    SOURCE, CodecovQuery(service=service, owner=repo.owner, repo=repo.repo, sha=sha)
                )
                document = json.loads(snapshot.content)
            except DataUnavailable as exc:
                return StepResult(coverage=note(self, "not_applicable", f"Codecov nicht erreichbar: {exc}"))
            except ValueError as exc:
                return StepResult(coverage=note(self, "not_applicable", f"ungültige Codecov-Antwort: {exc}"))
            totals = document.get("totals") or {}
            coverage = totals.get("coverage") if isinstance(totals, dict) else None
            if (
                isinstance(coverage, (int, float))
                and document.get("commitid") == sha
                and 0 <= coverage <= 100
            ):
                rows: list[tuple[str, str, float | None]] = [
                    ("imported_line_rate", REPO, r6(coverage / 100)),
                    ("imported_commits_behind", REPO, float(behind)),
                    ("imported_lines", REPO, float(totals.get("lines") or 0)),
                ]
                return StepResult(metrics=metric_table(self.id, rows), message=f"{SOURCE}@{sha}")
        return StepResult(
            coverage=note(
                self,
                "reduced",
                f"keine Codecov-Daten für den analysierten Commit oder die {params.max_commits_behind} Commits davor",
            )
        )
