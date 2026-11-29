"""Snapshot selection is capped: hundreds of release tags must not become hundreds of snapshots."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.pipeline.config import load_pipeline_config
from app.steps.repository.history import _cap


def test_cap_keeps_pinned_and_spreads_the_rest() -> None:
    start = datetime(2020, 1, 1, tzinfo=UTC)
    dates = {f"t{i}": start + timedelta(days=i) for i in range(500)}
    selected = {sha: {"tag": sha} for sha in dates}
    dates |= {"head": start + timedelta(days=600), "cut": start + timedelta(days=300)}
    selected |= {"head": {"head": None}, "cut": {"cutoff": "2025-03-01"}}
    keep = _cap(selected, dates, 12)  # type: ignore[arg-type]
    assert {"head", "cut"} <= keep and len(keep) == 13
    assert "t0" in keep and "t499" in keep


def test_global_snapshot_config_reaches_the_step() -> None:
    config = load_pipeline_config(Path(__file__).parents[2] / "pipeline.yaml")
    params = config.step_params("repository.snapshots")
    assert params["max_snapshots"] == config.snapshots.max_snapshots == 6
    assert params["baseline_step_months"] == 6
