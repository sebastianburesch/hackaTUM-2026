"""``analyze.coding_standard`` (BE-16): declared standard, derived standard and commit convention → ``STD-002``.

- **declared**: inventory of style/lint configurations from ``repo.profile``, introduction date (first commit that
  touched the file, from ``history.commits``) and the conformance in ``repo_config`` mode (from the lint steps);
- **derived**: distribution of identifier styles per (language, kind), dominant style, conformance rate, normalised
  Shannon entropy ("Konventions-Entropie"), dominant indentation and the p95 line length;
- **commit convention**: share of Conventional Commits 1.0.0 subjects per month (``convcommits``).

A *rise* of the entropy needs earlier snapshots and is evaluated by the timeline (BE-25); this step reports the
level only."""

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import ClassVar

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import grouped_anchor
from app.domain.models.findings import Finding
from app.domain.models.history import CommitLog
from app.domain.models.inventory import RepoProfile
from app.domain.models.metrics import MetricTable
from app.domain.models.parse import UniversalIndex
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.steps.quality._common import REPO, fact, metric_table, normalized_entropy, pct, r6, span
from app.steps.quality.conventions import KindConvention, convention_entropy, kind_conventions

_CONVENTIONAL = re.compile(
    r"^(feat|fix|chore|docs|style|refactor|perf|test|build|ci|revert)(\([^)]*\))?!?: \S"
)
"""Conventional Commits 1.0.0 subject line (``convcommits``)."""


def is_conventional(subject: str) -> bool:
    return bool(_CONVENTIONAL.match(subject))


def month_of(date: datetime) -> str:
    return f"{date.year:04d}-{date.month:02d}"


def nearest_rank(values: list[int], q: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


class StandardParams(StepParams):
    window_days: int = Field(default=365, ge=1)
    min_identifiers: int = Field(default=30, ge=1)
    """A (language, kind) needs this many classifiable identifiers before its entropy is judged."""
    max_findings: int = Field(default=5, ge=0)
    max_files_for_line_length: int = Field(default=3000, ge=0)
    max_file_bytes: int = Field(default=512 * 1024, ge=1)


@register_step
class CodingStandardStep(PipelineStep):
    id: ClassVar[str] = "analyze.coding_standard"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("syntax.files",)
    optional_requires: ClassVar[tuple[str, ...]] = (
        "repo.profile",
        "universal.files",
        "history.commits",
        "model.modules",
        "metrics/analyze.lint.*",
    )
    provides: ClassVar[tuple[str, ...]] = (
        "metrics/analyze.coding_standard",
        "findings/analyze.coding_standard",
    )
    Params: ClassVar[type[StepParams]] = StandardParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, StandardParams)
        syntax = ctx.inputs.get("syntax.files", SyntaxIndex)
        profile = ctx.inputs.maybe("repo.profile", RepoProfile)
        log = ctx.inputs.maybe("history.commits", CommitLog)
        rows: list[tuple[str, str, float | None]] = []
        rows += self._declared(ctx, profile, log)
        conventions = kind_conventions(list(syntax.files))
        entropy = convention_entropy(conventions)
        rows.append(("convention_entropy", REPO, entropy))
        identifiers = sum(c.total for c in conventions)
        rows.append(
            (
                "naming_conformance",
                REPO,
                r6(sum(c.conformance * c.total for c in conventions) / identifiers) if identifiers else None,
            )
        )
        rows += self._layout(ctx, params, syntax)
        if log is not None:
            rows += self._commits(ctx, params, log)
        findings = self._findings(ctx, params, conventions)
        return StepResult(findings=findings, metrics=metric_table(self.id, rows))

    def _declared(
        self, ctx: StepContext, profile: RepoProfile | None, log: CommitLog | None
    ) -> list[tuple[str, str, float | None]]:
        if profile is None:
            return [("declared_standards", REPO, None)]
        standards = profile.declared_standards
        rows: list[tuple[str, str, float | None]] = [
            ("declared_standards", REPO, float(len(standards))),
            (
                "declared_standards_unreadable",
                REPO,
                float(sum(not s.readable_without_execution for s in standards)),
            ),
        ]
        if log is not None:
            head = ctx.clock.now()
            first: dict[str, datetime] = {}
            for commit in log.commits:  # newest first → the last write wins = oldest commit
                for change in commit.files:
                    first[change.path] = commit.committer_date
            for standard in standards:
                introduced = first.get(standard.path)
                rows.append(
                    (
                        "standard_age_days",
                        f"file:{standard.path}",
                        float((head - introduced).days) if introduced is not None else None,
                    )
                )
        conformance = [
            value
            for table in ctx.inputs.glob("metrics/analyze.lint.*", MetricTable).values()
            if (value := table.repo_value("lint_conformance_repo_config")) is not None
        ]
        rows.append(
            ("standard_conformance", REPO, r6(sum(conformance) / len(conformance)) if conformance else None)
        )
        return rows

    def _layout(
        self, ctx: StepContext, params: StandardParams, syntax: SyntaxIndex
    ) -> list[tuple[str, str, float | None]]:
        rows: list[tuple[str, str, float | None]] = []
        universal = ctx.inputs.maybe("universal.files", UniversalIndex)
        if universal is not None:
            indents = Counter(f.style.indent for f in universal.files if f.style.indent in ("tabs", "spaces"))
            widths = Counter(
                str(f.style.indent_width) for f in universal.files if f.style.indent_width is not None
            )
            rows.append(
                (
                    "indent_spaces_share",
                    REPO,
                    r6(indents["spaces"] / sum(indents.values())) if indents else None,
                )
            )
            rows.append(("indent_width_entropy", REPO, normalized_entropy(widths)))
        if ctx.workdir is None:
            return rows
        lengths: list[int] = []
        for file in [f for f in syntax.files if not f.is_generated][: params.max_files_for_line_length]:
            try:
                text = ctx.read_source(file.path, params.max_file_bytes).decode("utf-8", "replace")
            except (OSError, ValueError, PermissionError):
                continue
            lengths.extend(len(line.expandtabs(4)) for line in text.splitlines() if line.strip())
        p95 = nearest_rank(lengths, 0.95)
        rows.append(("line_length_p95", REPO, float(p95) if p95 is not None else None))
        return rows

    def _commits(
        self, ctx: StepContext, params: StandardParams, log: CommitLog
    ) -> list[tuple[str, str, float | None]]:
        start = ctx.clock.now() - timedelta(days=params.window_days)
        commits = [c for c in log.commits if not c.is_merge and not c.is_bot and c.committer_date > start]
        if not commits:
            return [("conventional_commit_share", REPO, None)]
        per_month: dict[str, list[bool]] = defaultdict(list)
        for commit in commits:
            per_month[month_of(commit.committer_date)].append(is_conventional(commit.subject))
        share = sum(is_conventional(c.subject) for c in commits) / len(commits)
        rows: list[tuple[str, str, float | None]] = [("conventional_commit_share", REPO, share)]
        months = sorted(per_month)
        last = per_month[months[-1]]
        rows.append(("conventional_commit_share_last_month", REPO, sum(last) / len(last)))
        return rows

    def _findings(
        self, ctx: StepContext, params: StandardParams, conventions: list[KindConvention]
    ) -> tuple[Finding, ...]:
        threshold = float(ctx.rules.threshold("grading/quality.yaml#naming_entropy").value)
        by_language: dict[str, list[KindConvention]] = defaultdict(list)
        for convention in conventions:
            if convention.total >= params.min_identifiers and convention.entropy >= threshold:
                by_language[convention.language].append(convention)
        fb = ctx.findings.for_step(self)
        ranked = sorted(by_language.items(), key=lambda kv: (-max(c.entropy for c in kv[1]), kv[0]))
        for language, items in ranked[: params.max_findings]:
            worst = max(items, key=lambda c: (c.entropy, c.kind.value))
            files: dict[str, int] = defaultdict(int)
            for convention in items:
                for path, count in convention.minority_files:
                    files[path] += count
            top_files = sorted(files.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
            occurrences = tuple(span(ctx, path, 1) for path, _ in top_files)
            details = ", ".join(
                f"{c.kind.value}: {pct(c.conformance)} {c.dominant}"
                for c in sorted(items, key=lambda c: c.kind.value)
            )
            fb.add(
                rule_id="STD-002",
                entities=(REPO,),
                facts=(
                    fact(
                        self,
                        "convention_entropy",
                        f"{REPO}",
                        worst.entropy,
                        f"Konventions-Entropie {language}/{worst.kind.value}: {worst.entropy:.2f}",
                        unit="ratio",
                        spans=occurrences[:5],
                    ),
                ),
                occurrences=occurrences,
                anchor=grouped_anchor(f"naming:{language}", REPO),
                template_vars={
                    "language": language,
                    "kind": worst.kind.value,
                    "entropy": worst.entropy,
                    "dominant": worst.dominant,
                    "conformance": worst.conformance,
                    "details": details,
                    "files": len(files),
                },
            )
        return fb.build()
