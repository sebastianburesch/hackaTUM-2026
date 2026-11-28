"""Pipeline runner (Abschnitt 12.5): phases A (history), B (timeline snapshots) and C (HEAD).

Per step: applicability → cache key → cache hit (``cached``) or execution → contract-checked writes →
``step_runs`` + progress. Optional steps fail into coverage gaps; non-optional failures fail the job.
"""

import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from structlog.typing import FilteringBoundLogger

from app.contracts.artifacts import Key
from app.contracts.stages import STAGE_NAMES_DE, Scope, Stage
from app.domain.canonical import canonical_json, content_hash
from app.domain.determinism import HeadClock, step_seed
from app.domain.models.common import PRODUCT_NAME, CoverageNote
from app.domain.models.findings import FindingList
from app.domain.models.inventory import RepoProfile
from app.domain.models.metrics import MetricTable
from app.domain.models.rules import RuleCatalog
from app.domain.models.timeline import SnapshotList, SnapshotRef
from app.pipeline.artifacts import ArtifactContractError, RunArtifacts, ScopedReader
from app.pipeline.blobs import BlobPrefetch, collect_blob_tasks
from app.pipeline.cache import step_cache_key
from app.pipeline.config import PipelineConfig
from app.pipeline.context import AnalysisRef, RunInfo, StepContext
from app.pipeline.findings import FindingBuilderFactory
from app.pipeline.language import LanguageRegistry
from app.pipeline.registry import ExecutionPlan, PlannedStep, _provides_match
from app.pipeline.rules import NonProductionFilter
from app.pipeline.step import StepResult, ToolUnavailableError
from app.ports.artifacts import MEDIA_JSON, ArtifactReader, ArtifactStore, MissingArtifact, UndeclaredInput
from app.ports.git import GitError, GitPort, Worktrees
from app.ports.metadata import (
    ArtifactIndex,
    ArtifactRecord,
    StepCacheRepository,
    StepRunRecord,
    StepRunRepository,
    StepStatus,
)
from app.ports.services import (
    BlobCache,
    DataSnapshotPort,
    LinkProvider,
    LlmClient,
    ProgressEvent,
    ProgressEventType,
    ProgressReporter,
)
from app.ports.tools import ToolName, ToolRunner

COVERAGE_CACHE_KEY = "__coverage__"


class PipelineError(RuntimeError):
    pass


class StepFailed(PipelineError):
    def __init__(self, step_id: str, message: str) -> None:
        super().__init__(f"step {step_id} failed: {message}")
        self.step_id = step_id
        self.detail = message


class Cancelled(PipelineError):
    pass


class DeadlineExceeded(PipelineError):
    pass


@dataclass(frozen=True)
class RunnerDeps:
    store: ArtifactStore
    artifact_index: ArtifactIndex
    step_runs: StepRunRepository
    step_cache: StepCacheRepository
    tools: ToolRunner
    git: GitPort | None
    llm: LlmClient
    data: DataSnapshotPort
    links: LinkProvider
    blobs: BlobCache
    languages: LanguageRegistry
    rules: RuleCatalog
    non_production: NonProductionFilter
    progress: ProgressReporter
    worktrees: Worktrees | None
    log: FilteringBoundLogger
    cancel_requested: Callable[[], bool] = lambda: False
    prefetch: BlobPrefetch | None = None
    deadline_monotonic: float | None = None
    locale: str = "de"
    extra_env: Mapping[str, str] = field(default_factory=dict)
    system_inputs: Mapping[str, ArtifactReader] = field(default_factory=dict)


@dataclass(frozen=True)
class RunOutcome:
    artifacts: RunArtifacts
    coverage_notes: tuple[CoverageNote, ...]
    stubbed_keys: tuple[str, ...]
    tool_versions: dict[str, str]
    statuses: dict[tuple[str | None, str], StepStatus]
    """(snapshot SHA or None for HEAD, step ID) → status."""


def _now() -> datetime:
    return datetime.now(UTC)


class PipelineRunner:
    def __init__(
        self,
        *,
        plan: ExecutionPlan,
        config: PipelineConfig,
        deps: RunnerDeps,
        analysis: AnalysisRef,
        head: SnapshotRef,
    ) -> None:
        self._plan = plan
        self._config = config
        self._deps = deps
        self._analysis = analysis
        self._head = head
        self._artifacts = RunArtifacts(analysis.id, analysis.kind, deps.store, deps.artifact_index)
        self._notes: dict[str, CoverageNote] = {}
        self._statuses: dict[tuple[str | None, str], StepStatus] = {}
        self._clock = HeadClock(head.date)
        self._findings = FindingBuilderFactory(deps.rules, deps.non_production, analysis.kind)
        self._tool_versions = self._collect_tool_versions()
        for step_id in plan.missing:
            spec_owner = next((s.spec.module_id for s in plan.steps if s.id == step_id), None)
            self._note(
                CoverageNote(
                    step_id=step_id,
                    module_id=spec_owner or "unknown",
                    status="skipped",
                    reason="step not implemented yet and stubs disabled",
                )
            )

    # ------------------------------------------------------------------ public
    def run(self) -> RunOutcome:
        log = self._deps.log.bind(analysis_id=self._analysis.id)
        self._emit("job_started", {"kind": self._analysis.kind, "steps": len(self._plan.steps)})
        if self._analysis.kind == "repo":
            self._emit("phase_started", {"phase": "A"})
            for planned in self._plan.phase("A"):
                self._execute(planned, self._head, workdir=None, store_at=None, final=True)
            timeline = self._timeline_snapshots()
            self._prefetch_blobs([s.sha for s in timeline] + [self._head.sha])
            self._emit("phase_started", {"phase": "B", "snapshots": len(timeline)})
            for index, snapshot in enumerate(timeline, start=1):
                self._run_snapshot(snapshot, index, len(timeline))
        self._emit("phase_started", {"phase": "C"})
        self._artifacts.add_snapshot(self._head.sha)
        with self._checkout(self._head.sha) as workdir:
            current_stage: Stage | None = None
            for planned in self._plan.steps:
                if planned.phase == "A":
                    continue
                if current_stage is not None and planned.spec.stage != current_stage:
                    self._stage_done(current_stage)
                current_stage = planned.spec.stage
                scope_dir = None if planned.spec.scope is Scope.HISTORY else workdir
                store_at = None if planned.spec.scope is Scope.HISTORY else self._head.sha
                self._execute(planned, self._head, workdir=scope_dir, store_at=store_at, final=True)
            if current_stage is not None:
                self._stage_done(current_stage)
        log.info("pipeline_finished", steps=len(self._statuses), gaps=len(self._notes))
        return RunOutcome(
            artifacts=self._artifacts,
            coverage_notes=self._sorted_notes(),
            stubbed_keys=self._plan.stubbed_keys,
            tool_versions=dict(sorted(self._tool_versions.items())),
            statuses=dict(self._statuses),
        )

    # ------------------------------------------------------------------ phases
    def _timeline_snapshots(self) -> tuple[SnapshotRef, ...]:
        record = self._artifacts.lookup(None, Key.REPO_SNAPSHOTS)
        if record is None:
            return ()
        snapshots = self._artifacts.load(record)
        assert isinstance(snapshots, SnapshotList)
        return tuple(s for s in snapshots.timeline if s.sha != self._head.sha)

    def _prefetch_blobs(self, shas: list[str]) -> None:
        deps = self._deps
        if deps.prefetch is None or deps.git is None or not deps.languages.plugins:
            return
        try:
            tasks = collect_blob_tasks(
                deps.git, deps.languages, deps.blobs, shas, self._config.parse.max_file_bytes
            )
        except GitError as exc:
            deps.log.warning("blob_prefetch_skipped", reason=str(exc))
            return
        if tasks:
            deps.prefetch(tasks)

    def _run_snapshot(self, snapshot: SnapshotRef, index: int, total: int) -> None:
        self._artifacts.add_snapshot(snapshot.sha)
        self._emit("snapshot_started", {"sha": snapshot.sha, "index": index, "total": total})
        try:
            with self._checkout(snapshot.sha) as workdir:
                for planned in self._plan.phase("B"):
                    self._execute(planned, snapshot, workdir=workdir, store_at=snapshot.sha, final=False)
        except GitError as exc:
            self._note(
                CoverageNote(
                    step_id="runner.timeline",
                    module_id="backbone",
                    status="reduced",
                    reason=f"snapshot {snapshot.sha[:12]} could not be checked out: {exc}",
                )
            )

    @contextmanager
    def _checkout(self, sha: str) -> Iterator[Path | None]:
        if self._analysis.kind == "system" or self._deps.worktrees is None:
            with nullcontext(None) as nothing:
                yield nothing
            return
        with self._deps.worktrees.checkout(sha) as path:
            yield path

    def _stage_done(self, stage: Stage) -> None:
        self._emit("stage_finished", {"stage": int(stage), "name": STAGE_NAMES_DE[stage]})
        self._emit("partial_ready", {"stage": int(stage)})

    # ------------------------------------------------------------------ one step
    def _execute(
        self,
        planned: PlannedStep,
        snapshot: SnapshotRef,
        *,
        workdir: Path | None,
        store_at: str | None,
        final: bool,
    ) -> None:
        self._check_limits()
        spec, step = planned.spec, planned.step
        status_key = (None if snapshot.is_head else snapshot.sha, spec.id)
        started = _now()
        t0 = time.monotonic()
        self._emit(
            "step_started",
            {
                "step": spec.id,
                "stage": int(spec.stage),
                "module": spec.module_id,
                "snapshot": snapshot.sha,
                "head": snapshot.is_head,
            },
        )

        def finish(
            status: StepStatus,
            message: str = "",
            cache_key: str | None = None,
            input_hash: str | None = None,
            output_hash: str | None = None,
        ) -> None:
            duration = int((time.monotonic() - t0) * 1000)
            self._statuses[status_key] = status
            self._deps.step_runs.record(
                StepRunRecord(
                    analysis_id=self._analysis.id,
                    snapshot_sha=snapshot.sha,
                    step_id=spec.id,
                    stage=int(spec.stage),
                    module_id=spec.module_id,
                    status=status,
                    cache_key=cache_key,
                    input_hash=input_hash,
                    output_hash=output_hash,
                    duration_ms=duration,
                    tool_versions={
                        t.value: self._tool_versions[t.value]
                        for t in step.tools
                        if t.value in self._tool_versions
                    },
                    message=message[:2000],
                    started_at=started,
                    finished_at=_now(),
                )
            )
            self._emit(
                "step_finished",
                {
                    "step": spec.id,
                    "stage": int(spec.stage),
                    "module": spec.module_id,
                    "snapshot": snapshot.sha,
                    "head": snapshot.is_head,
                    "status": status,
                    "duration_ms": duration,
                },
            )

        try:
            params = step.Params.model_validate(self._config.step_params(spec.id))
        except ValidationError as exc:
            raise PipelineError(f"invalid parameters for {spec.id} in pipeline.yaml: {exc}") from exc

        missing = self._missing_inputs(step.requires, store_at)
        if missing:
            reason = f"missing input: {', '.join(missing)}"
            if final:
                self._note(
                    CoverageNote(step_id=spec.id, module_id=spec.module_id, status="skipped", reason=reason)
                )
            finish("skipped", reason)
            return

        profile = self._maybe_model(store_at, Key.REPO_PROFILE, RepoProfile)
        applicability = step.applies_to(profile, params)
        if not applicability.applies:
            if final:
                self._note(
                    CoverageNote(
                        step_id=spec.id,
                        module_id=spec.module_id,
                        status="not_applicable",
                        reason=applicability.reason,
                    )
                )
            finish("not_applicable", applicability.reason)
            return

        input_hashes = self._input_hashes(
            step.requires + step.optional_requires, step.snapshot_requires, store_at
        )
        input_hash = canonical_hash(input_hashes)
        cache_key = step_cache_key(
            step_id=spec.id,
            step_version=step.version,
            params=params.model_dump(mode="json"),
            input_hashes=input_hashes,
            tool_versions={t.value: self._tool_versions.get(t.value, "missing") for t in step.tools},
            commit_sha=snapshot.sha if self._analysis.kind == "repo" else self._analysis.head_sha,
            rules_version=self._deps.rules.version,
            plugin_fingerprint=self._deps.languages.fingerprint(),
        )
        location = None if spec.scope is Scope.HISTORY else store_at
        if self._try_cache(cache_key, location, final):
            finish("stubbed" if planned.is_stub else "cached", "cache hit", cache_key, input_hash)
            return

        ctx = self._context(planned, snapshot, workdir, store_at)
        try:
            result = step.run(ctx, params)
        except ToolUnavailableError as exc:
            if final:
                self._note(
                    CoverageNote(
                        step_id=spec.id, module_id=spec.module_id, status="not_applicable", reason=str(exc)
                    )
                )
            finish("not_applicable", str(exc))
            return
        except MissingArtifact as exc:
            reason = f"missing input at runtime: {exc}"
            if final:
                self._note(
                    CoverageNote(step_id=spec.id, module_id=spec.module_id, status="skipped", reason=reason)
                )
            finish("skipped", reason)
            return
        except (Cancelled, DeadlineExceeded):
            raise
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            if spec.optional and not isinstance(exc, (UndeclaredInput, ArtifactContractError)):
                if final:
                    self._note(
                        CoverageNote(
                            step_id=spec.id, module_id=spec.module_id, status="failed", reason=message[:500]
                        )
                    )
                finish("failed", message, cache_key, input_hash)
                return
            finish("failed", message, cache_key, input_hash)
            raise StepFailed(spec.id, message) from exc

        outputs = self._write_outputs(planned, result, store_at)
        if result.coverage is not None:
            blob = self._deps.store.put(canonical_json(result.coverage), MEDIA_JSON)
            outputs[COVERAGE_CACHE_KEY] = blob.content_hash
            if final:
                self._note(result.coverage)
        self._deps.step_cache.put(cache_key, spec.id, step.version, outputs)
        output_hash = canonical_hash(outputs)
        finish(
            "stubbed" if planned.is_stub else "succeeded", result.message, cache_key, input_hash, output_hash
        )

    # ------------------------------------------------------------------ helpers
    def _check_limits(self) -> None:
        if self._deps.cancel_requested():
            raise Cancelled("job cancellation requested")
        deadline = self._deps.deadline_monotonic
        if deadline is not None and time.monotonic() > deadline:
            raise DeadlineExceeded("job exceeded JOB_TIMEOUT_MIN")

    def _missing_inputs(self, keys: tuple[str, ...], store_at: str | None) -> list[str]:
        missing = []
        for key in keys:
            if "*" in key:
                if not self._artifacts.keys(store_at, key):
                    missing.append(key)
            elif self._artifacts.lookup(store_at, key) is None:
                missing.append(key)
        return missing

    def _maybe_model(self, store_at: str | None, key: str, model: type[BaseModel]) -> Any:
        record = self._artifacts.lookup(store_at, key)
        if record is None:
            return None
        loaded = self._artifacts.load(record)
        return loaded if isinstance(loaded, model) else None

    def _input_hashes(
        self, keys: tuple[str, ...], snapshot_keys: tuple[str, ...], store_at: str | None
    ) -> dict[str, str]:
        hashes: dict[str, str] = {}
        for pattern in keys:
            for key in self._artifacts.keys(store_at, pattern) if "*" in pattern else (pattern,):
                record = self._artifacts.lookup(store_at, key)
                if record is not None:
                    hashes[key] = record.content_hash
        for sha in self._artifacts.snapshots:
            for pattern in snapshot_keys:
                for key in self._artifacts.keys(sha, pattern):
                    record = self._artifacts.lookup(sha, key)
                    if record is not None:
                        hashes[f"{sha}:{key}"] = record.content_hash
        return hashes

    def _try_cache(self, cache_key: str, location: str | None, final: bool) -> bool:
        outputs = self._deps.step_cache.get(cache_key)
        if outputs is None:
            return False
        blobs = {k: self._deps.store.describe(h) for k, h in outputs.items()}
        if any(b is None for b in blobs.values()):
            return False
        for key, blob in blobs.items():
            assert blob is not None
            if key == COVERAGE_CACHE_KEY:
                if final:
                    note = CoverageNote.model_validate_json(self._deps.store.get(blob.content_hash))
                    self._note(note)
                continue
            self._artifacts.register(
                ArtifactRecord(
                    analysis_id=self._analysis.id,
                    snapshot_sha=location,
                    key=key,
                    content_hash=blob.content_hash,
                    path=blob.path,
                    size_bytes=blob.size_bytes,
                    media_type=blob.media_type,
                )
            )
        return True

    def _context(
        self, planned: PlannedStep, snapshot: SnapshotRef, workdir: Path | None, store_at: str | None
    ) -> StepContext:
        step = planned.step
        reader = ScopedReader(
            self._artifacts,
            store_at,
            tuple(step.requires) + tuple(step.optional_requires),
            tuple(step.snapshot_requires),
            planned.spec.id,
        )
        scratch = (
            self._deps.worktrees.scratch(f"{planned.spec.id}-{snapshot.sha[:12]}")
            if self._deps.worktrees is not None
            else Path.cwd()
        )
        return StepContext(
            analysis=self._analysis,
            snapshot=snapshot,
            workdir=workdir,
            mirror=self._deps.worktrees.mirror if self._deps.worktrees is not None else None,
            scratch=scratch,
            inputs=reader,
            tools=self._deps.tools,
            git=self._deps.git,
            llm=self._deps.llm,
            data=self._deps.data,
            links=self._deps.links,
            blobs=self._deps.blobs,
            languages=self._deps.languages,
            rules=self._deps.rules,
            findings=self._findings,
            progress=self._deps.progress,
            clock=self._clock,
            seed=step_seed(planned.spec.id),
            log=self._deps.log.bind(
                step_id=planned.spec.id, module_id=planned.spec.module_id, snapshot=snapshot.sha[:12]
            ),
            run=RunInfo(
                coverage_notes=self._sorted_notes(),
                stubbed_keys=self._plan.stubbed_keys,
                tool_versions=dict(sorted(self._tool_versions.items())),
                pipeline_version=self._config.pipeline_version,
                locale=self._deps.locale,
                product_name=PRODUCT_NAME,
            ),
            step_id=planned.spec.id,
            extra_env=self._deps.extra_env,
            system_inputs=self._deps.system_inputs,
        )

    def _write_outputs(
        self, planned: PlannedStep, result: StepResult, store_at: str | None
    ) -> dict[str, str]:
        spec = planned.spec
        artifacts: dict[str, BaseModel] = dict(result.artifacts)
        findings_key, metrics_key = Key.findings(spec.id), Key.metrics(spec.id)
        if result.findings:
            if findings_key in artifacts:
                raise ArtifactContractError(
                    f"{spec.id}: findings given twice (result.findings and artifacts)"
                )
            artifacts[findings_key] = FindingList(
                findings=tuple(sorted(result.findings, key=lambda f: f.fingerprint))
            )
        if result.metrics is not None:
            artifacts[metrics_key] = result.metrics
        if findings_key in spec.provides and findings_key not in artifacts:
            artifacts[findings_key] = FindingList(findings=())
        if metrics_key in spec.provides and metrics_key not in artifacts:
            artifacts[metrics_key] = MetricTable(step_id=spec.id, rows=())
        for key in artifacts:
            if not any(_provides_match(p, key) for p in spec.provides):
                raise ArtifactContractError(f"{spec.id} wrote {key!r} which it does not declare in provides")
        exact_missing = [k for k in spec.provides if "*" not in k and k not in artifacts]
        if exact_missing:
            raise ArtifactContractError(f"{spec.id} did not produce declared artifacts: {exact_missing}")
        outputs: dict[str, str] = {}
        for key in sorted(artifacts):
            location = None if spec.scope is Scope.HISTORY else store_at
            record = self._artifacts.write(location, key, artifacts[key], spec.id)
            outputs[key] = record.content_hash
        return outputs

    def _collect_tool_versions(self) -> dict[str, str]:
        tools: set[ToolName] = {t for s in self._plan.steps for t in s.step.tools}
        versions: dict[str, str] = {}
        for tool in sorted(tools):
            version = self._deps.tools.version(tool)
            if version is not None:
                versions[tool.value] = version
        for plugin_id, version in self._deps.languages.versions().items():
            versions[f"plugin:{plugin_id}"] = version
        return versions

    def _note(self, note: CoverageNote) -> None:
        self._notes[note.step_id] = note

    def _sorted_notes(self) -> tuple[CoverageNote, ...]:
        return tuple(self._notes[k] for k in sorted(self._notes))

    def _emit(self, event: ProgressEventType, data: dict[str, Any]) -> None:
        self._deps.progress.emit(ProgressEvent(analysis_id=self._analysis.id, event=event, data=data))


def canonical_hash(value: Mapping[str, str]) -> str:
    return content_hash(dict(value))
