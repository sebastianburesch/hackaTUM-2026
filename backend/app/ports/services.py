"""Small service ports used by steps through ``StepContext``: blob cache, data snapshots, links, LLM,
progress (Abschnitt 12.2, 13.4, 13.5, 16.3)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from app.domain.models.common import CodeSpan
from app.domain.models.llm import LlmRequest, LlmResponse

# --- blob cache (stage 2) ---------------------------------------------------------------------------------


class BlobCache(Protocol):
    """Parse results per blob: key = sha256(plugin_id|plugin_version|grammar_version|blob_id|params)."""

    def get(self, key: str) -> bytes | None: ...

    def put(self, key: str, plugin_id: str, data: bytes) -> None: ...


# --- external data snapshots (Abschnitt 9.7) --------------------------------------------------------------


@dataclass(frozen=True)
class DataSnapshot:
    id: str
    source: str
    fetched_at: datetime
    content_hash: str
    content: bytes


class DataUnavailable(Exception):
    """``OFFLINE_MODE`` or the source failed: the module reports a coverage gap, not an error."""


class DataSnapshotPort(Protocol):
    def get(self, source_id: str, query: BaseModel) -> DataSnapshot:
        """Fetched once per analysis, stored as data snapshot, identical afterwards."""
        ...

    def used(self) -> tuple[DataSnapshot, ...]:
        """Snapshots used during this analysis (for ``report.meta.data_snapshots``)."""
        ...


# --- permalinks (Abschnitt 16.3) --------------------------------------------------------------------------


class LinkProvider(Protocol):
    """Always with SHA, never with a branch. ``None`` = host without links (button hidden)."""

    def file_url(self, span: CodeSpan) -> str | None: ...

    def commit_url(self, repo: str, sha: str) -> str | None: ...

    def compare_url(self, repo: str, base: str, head: str) -> str | None: ...

    def pull_request_url(self, repo: str, number: int) -> str | None:
        """GitHub pull request / GitLab merge request ``number``; ``None`` for other hosts."""
        ...


# --- LLM (Abschnitt 13.5; adapters in BE-23) --------------------------------------------------------------


class LlmClient(Protocol):
    def complete_json(self, req: LlmRequest) -> LlmResponse | None:
        """``None`` = not available (``NullLlmClient``)."""
        ...

    @property
    def enabled(self) -> bool: ...

    @property
    def provider(self) -> str: ...


# --- progress (Abschnitt 12.5 step 6) ---------------------------------------------------------------------

ProgressEventType = Literal[
    "job_started",
    "phase_started",
    "snapshot_started",
    "step_started",
    "step_finished",
    "stage_finished",
    "partial_ready",
    "llm_usage",
    "done",
    "failed",
]


@dataclass(frozen=True)
class ProgressEvent:
    analysis_id: str
    event: ProgressEventType
    data: dict[str, Any]


class ProgressReporter(Protocol):
    def emit(self, event: ProgressEvent) -> None:
        """Persist (``step_runs``) and broadcast (``NOTIFY progress``) a progress event."""
        ...
