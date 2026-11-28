"""``model.cochange`` (BE-14): file pairs changed together (Zimmermann et al. 2005, code-maat ``coupling``)."""

from collections import Counter
from itertools import combinations
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import file_id
from app.domain.models.history import CoChangePair, CoChangeTable, CommitLog
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.evolution._common import HistoryParams, r6, rename_map, touched, window_commits


class CoChangeParams(HistoryParams):
    min_shared_revisions: int = Field(default=5, ge=1)
    """[MVP: ``MIN_COUPLING``] at least 5 shared revisions (code-maat ``--min-shared-revs`` default is 5)."""


@register_step
class CoChangeStep(PipelineStep):
    id: ClassVar[str] = "model.cochange"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.MODEL
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    provides: ClassVar[tuple[str, ...]] = ("history.cochange",)
    Params: ClassVar[type[StepParams]] = CoChangeParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, CoChangeParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        window = params.window_days * 2
        renames = rename_map(log)
        revisions: Counter[str] = Counter()
        shared: Counter[tuple[str, str]] = Counter()
        commits = 0
        for commit in window_commits(log, params, ctx.clock.now(), window):
            paths = touched(commit, renames)
            if not paths or len(paths) > params.max_changeset_size:
                continue
            commits += 1
            ids = [file_id(p) for p in paths]
            revisions.update(ids)
            shared.update(combinations(ids, 2))
        pairs = []
        for (a, b), n in shared.items():
            if n < params.min_shared_revisions:
                continue
            ra, rb = revisions[a], revisions[b]
            pairs.append(
                CoChangePair(
                    a=a,
                    b=b,
                    shared_revisions=n,
                    degree=r6(min(1.0, n / ((ra + rb) / 2))),
                    support=r6(n / commits),
                    confidence_ab=r6(n / ra),
                    confidence_ba=r6(n / rb),
                    coupling_min=r6(n / min(ra, rb)),
                )
            )
        pairs.sort(key=lambda p: (-p.shared_revisions, -p.degree, p.a, p.b))
        table = CoChangeTable(
            window_days=window,
            min_shared_revisions=params.min_shared_revisions,
            revisions=dict(sorted(revisions.items())),
            pairs=tuple(pairs),
        )
        return StepResult(artifacts={"history.cochange": table})
