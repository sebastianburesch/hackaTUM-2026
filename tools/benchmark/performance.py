"""Runtime report from ``step_runs.duration_ms`` (OPS-01) – pure functions, no backend imports."""

from __future__ import annotations

import fnmatch
from collections.abc import Mapping, Sequence
from typing import Any


def aggregate(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per step: total ms over all snapshots, number of runs, cache hits (``cached`` status), slowest single run."""
    acc: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = acc.setdefault(
            row["step_id"],
            {
                "step_id": row["step_id"],
                "module": row["module"],
                "total_ms": 0,
                "runs": 0,
                "cached": 0,
                "max_ms": 0,
            },
        )
        item["total_ms"] += int(row["duration_ms"])
        item["runs"] += 1
        item["cached"] += 1 if "cached" in str(row["status"]) else 0
        item["max_ms"] = max(item["max_ms"], int(row["duration_ms"]))
    return sorted(acc.values(), key=lambda i: (-i["total_ms"], i["step_id"]))


def check_budgets(steps: Sequence[Mapping[str, Any]], budgets: Mapping[str, float]) -> list[str]:
    """Budget violations; ``budgets`` maps a step glob (``parse.*``) to seconds summed over matching steps."""
    out: list[str] = []
    for pattern, limit_s in sorted(budgets.items()):
        total = sum(s["total_ms"] for s in steps if fnmatch.fnmatchcase(s["step_id"], pattern)) / 1000
        if total > limit_s:
            out.append(f"`{pattern}`: {total:.1f} s > Budget {limit_s:.0f} s")
    return out


def _s(ms: float) -> str:
    return f"{ms / 1000:.1f}"


def markdown(repo: str, result: Mapping[str, Any], budgets: Mapping[str, float], *, top: int = 15) -> str:
    steps = aggregate(result.get("steps", ()))
    total_ms = sum(s["total_ms"] for s in steps)
    lines = [f"### {repo}", ""]
    loc = f"{result.get('loc', 0):,}".replace(",", ".")
    lines.append(
        f"- Commit `{result.get('sha', '')[:12]}`, {loc} LOC (scc), {result.get('findings', '?')} Findings"
    )
    lines.append(
        f"- Erstanalyse (Wanduhr): **{result.get('wall_s', 0) / 60:.1f} min**; Summe der Schritte {_s(total_ms)} s"
    )
    if (warm := result.get("rerun_wall_s")) is not None:
        lines.append(f"- Folgeanalyse mit warmem Blob-Cache: **{warm / 60:.1f} min**")
    if (rob := result.get("robustness")) is not None:
        lines.append(
            f"- Robustheit: Top-10-Jaccard {rob.get('top10_jaccard')}, Report-Hash gleich: {rob.get('report_hash_equal')}"
        )
    violations = check_budgets(steps, budgets)
    lines.append(f"- Budgets: {'alle eingehalten' if not violations else '; '.join(violations)}")
    lines += [
        "",
        "| Schritt | Modul | Summe s | Läufe | davon Cache | max s |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for s in steps[:top]:
        lines.append(
            f"| `{s['step_id']}` | {s['module']} | {_s(s['total_ms'])} | {s['runs']} | {s['cached']} | {_s(s['max_ms'])} |"
        )
    return "\n".join(lines) + "\n"
