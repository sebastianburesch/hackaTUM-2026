"""``analyze.many_cooks`` (BE-15) [POC]: files with many minor contributors and a high change rate.

Bird et al. 2011 ("Don't touch my code!"): the number of *minor* contributors (less than 5 % of the changes to a
component) correlates with pre- and post-release defects. Shares are computed over the whole relevant history
(same filter and rename tracking as ``model.ownership``), the change rate over the recent window."""

from collections import Counter
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import file_id
from app.domain.models.history import AuthorTable, CommitLog
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.knowledge._common import (
    REPO,
    change_counts,
    fact,
    metric_table,
    path_span,
    relevant_commits,
    rename_map,
    short_name,
    touched,
)


class ManyCooksParams(StepParams):
    window_days: int = Field(default=365, ge=1)
    exclude_bots: bool = True
    minor_share: float = Field(default=0.05, gt=0.0, lt=1.0)
    """Bird et al. 2011: a minor contributor made less than 5 % of the changes."""
    min_minor_authors: int = Field(default=3, ge=1)
    """heuristic:be-15 – at least three minor contributors."""
    min_revisions: int = Field(default=10, ge=1)
    """heuristic:be-15 – at least ten changes in the window ("high change rate")."""
    max_findings: int = Field(default=5, ge=0)


@register_step
class ManyCooksStep(PipelineStep):
    id: ClassVar[str] = "analyze.many_cooks"
    module_id: ClassVar[str] = "be-15"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    optional_requires: ClassVar[tuple[str, ...]] = ("history.ownership", "history.authors")
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.many_cooks", "findings/analyze.many_cooks")
    Params: ClassVar[type[StepParams]] = ManyCooksParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ManyCooksParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        authors = ctx.inputs.maybe("history.authors", AuthorTable)
        bots = frozenset(a.id for a in authors.authors if a.is_bot) if authors is not None else frozenset()
        renames = rename_map(log)
        end = ctx.clock.now()
        counts = change_counts(relevant_commits(log, params.exclude_bots, end, None, bots), renames)
        recent: Counter[str] = Counter()
        for commit in relevant_commits(log, params.exclude_bots, end, params.window_days, bots):
            recent.update(touched(commit, renames))

        cooks: list[tuple[str, int, int, int]] = []
        rows: list[tuple[str, str, float | None]] = []
        for path, changes in sorted(counts.changes.items()):
            total = sum(changes.values())
            minor = sum(1 for n in changes.values() if n / total < params.minor_share)
            if minor:
                rows.append(("minor_contributors", file_id(path), float(minor)))
            if recent[path]:
                rows.append(("changes_window", file_id(path), float(recent[path])))
            if minor >= params.min_minor_authors and recent[path] >= params.min_revisions:
                cooks.append((path, minor, recent[path], len(changes)))
        cooks.sort(key=lambda c: (-c[1], -c[2], c[0]))
        rows.append(("many_cooks_files", REPO, float(len(cooks))))

        fb = ctx.findings.for_step(self)
        for path, minor, revisions, contributors in cooks[: params.max_findings]:
            fid = file_id(path)
            span = path_span(ctx, path)
            facts = (
                fact(
                    self,
                    "minor_contributors",
                    fid,
                    minor,
                    f"{minor} von {contributors} Autoren mit weniger als 5 % der Änderungen",
                    unit="authors",
                    spans=(span,),
                ),
                fact(
                    self,
                    "changes_window",
                    fid,
                    revisions,
                    f"{revisions} Änderungen in den letzten {params.window_days} Tagen",
                    unit="commits",
                    spans=(span,),
                ),
            )
            fb.add(
                rule_id="KNO-004",
                entities=(fid,),
                facts=facts,
                template_vars={
                    "name": short_name(path),
                    "path": path,
                    "minor": minor,
                    "contributors": contributors,
                    "revisions": revisions,
                    "days": params.window_days,
                },
                primary_span=span,
            )
        return StepResult(artifacts={}, findings=fb.build(), metrics=metric_table(self.id, rows))
