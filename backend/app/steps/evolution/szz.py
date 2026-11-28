"""``analyze.szz`` (BE-14): B-SZZ (Śliwerski et al. 2005) over the most recent fix commits.

For every fix commit, the lines it deletes or modifies are blamed in the parent revision
(``blame -w -C --line-porcelain <fix>^ -- <file>``, through the GitPort); the blamed commits are the
bug-inducing candidates. Blank and comment-only lines are skipped. Known limitations (Kim et al. 2006): fix
commits are recognised from their subject (``is_bugfix``), refactorings inside a fix are blamed as well, renamed
files are followed only through the rename map of the history, not inside the fix itself."""

import re
from collections import Counter, defaultdict
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.ids import file_id
from app.domain.models.graph import ModulePartition
from app.domain.models.history import CommitLog, CommitRecord
from app.domain.models.parse import LocTable
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.git import BlameOpts, GitError, GitPort
from app.steps.evolution._common import (
    REPO,
    HistoryParams,
    code_lines,
    fact,
    file_span,
    is_relevant,
    metric_table,
    module_lookup,
    r6,
    reduced,
    rename_map,
    total_lines,
    touched,
)

_COMMENT_ONLY = re.compile(r"^\s*(//|#|/\*|\*|\*/|<!--|--|;)")


def changed_lines(git: GitPort, fix: CommitRecord, path: str) -> set[int]:
    """Line numbers (in the parent revision) deleted or modified by ``fix`` in ``path``."""
    lines: set[int] = set()
    for hunk in git.diff_unified0(fix.parents[0], fix.sha, path):
        if hunk.old_count:
            lines.update(range(hunk.old_start, hunk.old_start + hunk.old_count))
    return lines


def code_only(git: GitPort, sha: str, path: str, lines: set[int]) -> set[int]:
    data = git.show(sha, path)
    if data is None:
        return set()
    text = data.decode("utf-8", errors="replace").splitlines()
    return {
        n
        for n in lines
        if 0 < n <= len(text) and text[n - 1].strip() and not _COMMENT_ONLY.match(text[n - 1])
    }


def inducing_commits(git: GitPort, fix: CommitRecord, path: str) -> set[str]:
    parent = fix.parents[0]
    lines = code_only(git, parent, path, changed_lines(git, fix, path))
    if not lines:
        return set()
    blame = git.blame(parent, path, BlameOpts(line_range=(min(lines), max(lines))))
    return {b.commit_sha for b in blame if b.line in lines and b.commit_sha != fix.sha}


class SzzParams(HistoryParams):
    max_fixes: int = Field(default=500, ge=1)
    """The most recent 500 fix commits (runtime bound)."""
    min_defects: int = Field(default=3, ge=1)
    """heuristic:be-14 – EVO-004 needs at least 3 bug-inducing commits in a file ..."""
    density_factor: float = Field(default=2.0, ge=1.0)
    """... and a defect density of at least 2× the repository average."""
    max_findings: int = Field(default=5, ge=0)


@register_step
class SzzStep(PipelineStep):
    id: ClassVar[str] = "analyze.szz"
    module_id: ClassVar[str] = "be-14"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("history.commits",)
    optional_requires: ClassVar[tuple[str, ...]] = ("syntax.files", "metrics.loc", "model.modules")
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.szz", "findings/analyze.szz")
    Params: ClassVar[type[StepParams]] = SzzParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, SzzParams)
        log = ctx.inputs.get("history.commits", CommitLog)
        loc = ctx.inputs.maybe("metrics.loc", LocTable)
        module_of = module_lookup(ctx.inputs.maybe("model.modules", ModulePartition))
        renames = rename_map(log)
        relevant = [c for c in log.commits if is_relevant(c, params)]
        fixes = [c for c in relevant if c.is_bugfix and c.parents][: params.max_fixes]
        if ctx.git is None:
            return StepResult(
                metrics=metric_table(self.id, []), coverage=reduced(self, "no git mirror available")
            )
        defects: dict[str, set[str]] = defaultdict(set)
        failures = 0
        for fix in fixes:
            for change in fix.files:
                if not change.deleted or change.old_path:
                    continue
                try:
                    shas = inducing_commits(ctx.git, fix, change.path)
                except GitError:
                    failures += 1
                    continue
                if shas:
                    defects[renames.get(change.path, change.path)].update(shas)
        changes: Counter[str] = Counter()
        fix_changes: Counter[str] = Counter()
        for commit in relevant:
            paths = touched(commit, renames)
            changes.update(paths)
            if commit.is_bugfix:
                fix_changes.update(paths)
        code = code_lines(loc)
        density = {p: r6(len(s) / (code[p] / 1000)) for p, s in defects.items() if code.get(p)}
        module_defects: Counter[str] = Counter()
        module_code: Counter[str] = Counter()
        for path, lines in code.items():
            module = module_of(path)
            if module:
                module_code[module] += lines
                module_defects[module] += len(defects.get(path, ()))
        rows: list[tuple[str, str, float | None]] = [
            ("szz_fixes_analyzed", REPO, float(len(fixes))),
            ("szz_inducing_commits", REPO, float(len(set().union(*defects.values())) if defects else 0)),
        ]
        for path, shas in defects.items():
            rows.append(("defects", file_id(path), float(len(shas))))
            rows.append(("defect_density", file_id(path), density.get(path)))
        for module, lines in module_code.items():
            rows.append(
                ("defect_density", module, r6(module_defects[module] / (lines / 1000)) if lines else None)
            )
        for path, n in fix_changes.items():
            rows.append(("bugfix_density", file_id(path), r6(n / changes[path])))
        total_code = sum(code.values())
        average = sum(len(s) for s in defects.values()) / (total_code / 1000) if total_code else None
        candidates = [
            p
            for p, shas in defects.items()
            if len(shas) >= params.min_defects
            and (average is None or p not in density or density[p] >= params.density_factor * average)
        ]
        candidates.sort(key=lambda p: (-(density.get(p) or 0.0), -len(defects[p]), p))
        fb = ctx.findings.for_step(self)
        lengths = total_lines(loc)
        for path in candidates[: params.max_findings]:
            entity = file_id(path)
            span = file_span(path, lengths.get(path), ctx.commit_sha)
            n = len(defects[path])
            label = f"{n} fehlerverursachende Commits (SZZ)"
            if path in density:
                label += f", {density[path]:.1f} per 1,000 lines"
            fb.add(
                rule_id="EVO-004",
                entities=(entity,),
                facts=(fact(self, "defects", entity, n, label, spans=(span,)),),
                primary_span=span,
                template_vars={
                    "name": path.rsplit("/", 1)[-1],
                    "path": path,
                    "defects": n,
                    "density": density.get(path),
                    "average": r6(average) if average is not None else None,
                },
            )
        coverage = reduced(self, f"{failures} blame/diff calls failed") if failures else None
        return StepResult(findings=fb.build(), metrics=metric_table(self.id, rows), coverage=coverage)
