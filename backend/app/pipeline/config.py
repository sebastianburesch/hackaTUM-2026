"""``pipeline.yaml`` (Abschnitt 12.4) and the ``config_hash`` (Abschnitt 9.8)."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.domain.canonical import canonical_json, sha256_bytes
from app.domain.models.scores import GradingConfig


class _Cfg(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SnapshotConfig(_Cfg):
    strategy: str = "adaptive_first_parent"
    max_snapshots: int = Field(default=28, ge=1)
    baseline_months: int = Field(default=12, ge=0)
    baseline_step_months: int = Field(default=3, ge=1)
    include_tags: bool = True
    pinned_dates: tuple[str, ...] = ("2025-03-01",)


class HistoryConfig(_Cfg):
    window_days: int = Field(default=365, ge=1)
    max_changeset_size: int = Field(default=30, ge=1)
    exclude_bots: bool = True


class ParseConfig(_Cfg):
    max_file_bytes: int = Field(default=2 * 1024 * 1024, ge=1)
    blob_fanout_threshold: int = Field(default=2000, ge=1)
    blob_batch_size: int = Field(default=200, ge=1)


class RankingConfig(_Cfg):
    top_n: int = Field(default=5, ge=1)
    fix_first_n: int = Field(default=10, ge=1)
    max_same_rule_in_top: int = Field(default=2, ge=1)
    max_same_module_in_top: int = Field(default=2, ge=1)


class SystemConfig(_Cfg):
    cochange_window_hours: int = Field(default=48, ge=1)


class PipelineConfig(_Cfg):
    version: int = 1
    pipeline_version: str
    snapshots: SnapshotConfig = SnapshotConfig()
    history: HistoryConfig = HistoryConfig()
    parse: ParseConfig = ParseConfig()
    steps: dict[str, dict[str, Any]] = Field(default_factory=dict)
    """One block per step; ``enabled: false`` disables it, other keys override the step's ``Params``."""
    stubs: tuple[str, ...] = ()
    """Artifact keys whose producer is forced to the fixture stub (isolated module tests)."""
    stub_fixture: str | None = None
    """Fixture set the stubs read (``layered-java``); ``None`` disables stubs. Set via ``PIPELINE_STUB_FIXTURE``."""
    stub_fixture_system: str | None = None
    grading: GradingConfig
    ranking: RankingConfig = RankingConfig()
    system: SystemConfig = SystemConfig()

    def step_enabled(self, step_id: str, default: bool = True) -> bool:
        block = self.steps.get(step_id) or {}
        value = block.get("enabled", default)
        return bool(value)

    def step_params(self, step_id: str) -> dict[str, Any]:
        block = dict(self.steps.get(step_id) or {})
        block.pop("enabled", None)
        if step_id == "repository.snapshots":
            # the global `snapshots:` section configures the snapshot selection; a step block may still override it
            defaults = self.snapshots.model_dump(exclude={"strategy"})
            block = {**defaults, **block}
        return block

    def stub_set(self, kind: str) -> str | None:
        return self.stub_fixture_system if kind == "system" else self.stub_fixture


def load_pipeline_config(path: Path, overrides: dict[str, Any] | None = None) -> PipelineConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if overrides:
        raw.update({k: v for k, v in overrides.items() if v is not None})
    return PipelineConfig.model_validate(raw)


def config_hash(
    config: PipelineConfig,
    *,
    rules_version: str,
    tool_versions: dict[str, str],
    plugin_fingerprint: str,
) -> str:
    """sha256 over the canonical JSON of the pipeline config, rule catalog version, tool versions,
    pipeline version and the grammar/plugin versions (Abschnitt 9.8)."""
    payload = {
        "pipeline": config.model_dump(mode="json"),
        "rules_version": rules_version,
        "tool_versions": dict(sorted(tool_versions.items())),
        "pipeline_version": config.pipeline_version,
        "plugins": plugin_fingerprint,
    }
    return sha256_bytes(canonical_json(payload))
