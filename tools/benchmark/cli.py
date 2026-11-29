"""OPS-01 entry points (called by ``make benchmark|precompute|self-analyze``; run from ``backend/`` with uv).

    uv run python ../tools/benchmark/cli.py benchmark   [--repos ../benchmark/repos.yaml] [--limit N] [--language java]
    uv run python ../tools/benchmark/cli.py precompute  [--config ../benchmark/precompute.yaml] [--only artemis]
    uv run python ../tools/benchmark/cli.py self-analyze

Outputs (all deterministic apart from runtimes):
- ``backend/rules/grading/calibration.json`` (benchmark; consumed by BE-21, CCR-0140)
- ``benchmark/results/<name>.json`` (raw per-repo results: SHA, LOC, step durations, robustness, exports)
- ``benchmark/performance.md`` (runtime per step and budgets, Abschnitt 31)
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness
from calibrate import SystemSample, build_calibration
from performance import markdown

ROOT = harness.ROOT
CONFIG_DIR = ROOT / "benchmark"
RESULTS = CONFIG_DIR / "results"
CALIBRATION = harness.BACKEND / "rules" / "grading" / "calibration.json"


def _yaml(path: Path) -> Any:
    return harness.yaml.safe_load(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )


def _sub_rating_specs() -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for file in sorted((harness.BACKEND / "rules" / "grading").glob("*.yaml")):
        specs.extend(_yaml(file).get("sub_ratings") or [])
    return specs


# --- benchmark ---------------------------------------------------------------------------------------------------


def cmd_benchmark(args: argparse.Namespace) -> int:
    corpus = _yaml(Path(args.repos))["repos"]
    if args.language:
        corpus = [r for r in corpus if r["language"] == args.language]
    if args.limit:
        corpus = corpus[: args.limit]
    systems: list[SystemSample] = []
    failed: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="reposcope-bench-") as tmp:
        root = Path(tmp)
        backend = harness.make_backend(
            data_dir=root / "data",
            pipeline=harness.benchmark_pipeline(root / "pipeline.benchmark.yaml"),
            offline_mode=True,  # no OSV/registry lookups: calibration must not depend on the network state
            llm_provider="none",
        )
        try:
            for i, repo in enumerate(corpus, 1):
                print(f"[{i}/{len(corpus)}] {repo['url']}", flush=True)
                run = harness.analyze(
                    backend, repo["url"].rsplit("/", 1)[-1], repo["url"], sha=repo.get("sha")
                )
                if run.analysis.status != "succeeded":
                    failed[repo["url"]] = str(run.analysis.status)
                    continue
                systems.append(
                    harness.sample(
                        backend,
                        run,
                        url=repo["url"],
                        language=repo["language"],
                        size_class=repo.get("size_class", "?"),
                        name=repo["url"],
                    )
                )
            config_hash = backend.config_hash
        finally:
            backend.close()
    calibration = build_calibration(
        systems, _sub_rating_specs(), config_hash=config_hash, generated_on=date.today().isoformat()
    )
    calibration["failed"] = dict(sorted(failed.items()))
    _write_json(Path(args.out), calibration)
    print(
        f"{len(systems)} systems calibrated ({len(failed)} failed) → {args.out}; "
        f"{len(calibration['sub_ratings'])} sub-ratings, skipped: {len(calibration['skipped'])}"
    )
    return 0 if systems else 1


# --- precompute / self-analyze ------------------------------------------------------------------------------------


def _check_size(entry: dict[str, Any], result: dict[str, Any], criteria: dict[str, Any]) -> list[str]:
    problems = []
    if result["loc"] < criteria.get("min_loc", 0):
        problems.append(f"{result['loc']} LOC < {criteria['min_loc']}")
    if (years := result.get("history_years")) is not None and years < criteria.get("min_history_years", 0):
        problems.append(f"Historie {years:.1f} Jahre < {criteria['min_history_years']}")
    return problems


def _history_years(backend: Any, analysis: Any) -> float | None:
    table = backend.artifacts.maybe(analysis, harness.Key.HISTORY_COMMITS, harness.CommitLog)
    dates = [c.committer_date for c in table.commits] if table and table.commits else []
    return (max(dates) - min(dates)).days / 365.25 if dates else None


def _precompute_one(
    backend: Any, entry: dict[str, Any], cfg: dict[str, Any], local: Path | None = None
) -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from app.api.main import create_app

    name = entry["name"]
    print(f"== {name}: {entry['url']}", flush=True)
    run = harness.analyze(
        backend, entry.get("project_name", name), entry["url"], local_path=local, sha=entry.get("sha")
    )
    a = run.analysis
    result: dict[str, Any] = {
        "name": name,
        "url": entry["url"],
        "analysis_id": a.id,
        "project_id": run.project_id,
        "status": str(a.status),
        "sha": a.commit_sha or "",
        "wall_s": round(run.wall_s, 1),
    }
    if a.status != "succeeded":
        return result
    result["loc"] = harness.total_loc(backend, a)
    try:
        result["history_years"] = _history_years(backend, a)
    except Exception as exc:
        result["history_years"] = None
        result["history_error"] = repr(exc)
    result["size_problems"] = _check_size(entry, result, cfg.get("criteria", {}))
    result["steps"] = harness.step_durations(backend, a)
    if entry.get("robustness", True):
        result["robustness"] = harness.robustness(backend, a, local_path=local)
    client = TestClient(create_app(backend))
    rules: list[str] = []
    arch: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"limit": 500, **({"cursor": cursor} if cursor else {})}
        page = client.get(f"/api/v1/analyses/{a.id}/findings", params=params).json()
        items = page.get("items", [])
        rules += [item["ruleId"] for item in items]
        arch += [
            {"rule": i["ruleId"], "title": i.get("title"), "path": (i.get("primarySpan") or {}).get("path")}
            for i in items
            if i["ruleId"].startswith("ARCH-")
        ]
        cursor = page.get("nextCursor")
        if not cursor:
            break
    result["findings"] = len(rules)
    result["finding_rules"] = sorted(set(rules))
    result["arch_findings"] = arch
    exports: dict[str, str] = {}
    for kind in entry.get("exports", cfg.get("exports", [])):
        response = client.post(f"/api/v1/analyses/{a.id}/exports", json={"type": kind})
        exports[kind] = str(response.status_code)
    comparisons: dict[str, Any] = {}
    for preset in entry.get("presets", cfg.get("presets", [])):
        response = client.post(
            f"/api/v1/projects/{run.project_id}/comparisons",
            json={"base": {"preset": preset}, "head": {"preset": preset}},
        )
        comparisons[preset] = (
            response.json()
            if response.status_code < 300
            else {"error": response.status_code, "detail": response.text[:300]}
        )
    harness.drain(backend)
    for preset, accepted in comparisons.items():
        if cid := accepted.get("comparisonId"):
            got = client.get(f"/api/v1/comparisons/{cid}")
            comparisons[preset] = {
                "comparisonId": cid,
                "status": got.json().get("status") if got.status_code == 200 else got.status_code,
            }
    result["exports"] = exports
    result["comparisons"] = comparisons
    if entry.get("rerun", True):
        warm = harness.reanalyze(backend, run, local_path=local)
        result["rerun_wall_s"] = round(warm, 1) if warm is not None else None
    return result


def _write_performance(results: list[dict[str, Any]], budgets: dict[str, float], title: str) -> None:
    path = CONFIG_DIR / "performance.md"
    header = [
        "# Performance (OPS-01)",
        "",
        "Generated by `make precompute` / `make self-analyze` from `step_runs.duration_ms`. Target (Abschnitt 31):",
        f"first analysis incl. timeline < {budgets.get('*', 1800) / 60:.0f} min per repo on 2 cores / 2 workers;",
        "follow-up analyses of a new commit clearly faster through the blob cache. Bottlenecks go to the owning module.",
        "",
        f"## {title} ({date.today().isoformat()})",
        "",
    ]
    body = [markdown(r["name"], r, budgets) for r in results if r.get("status") == "succeeded"]
    failed = [f"- {r['name']}: {r.get('status')}" for r in results if r.get("status") != "succeeded"]
    path.write_text(
        "\n".join(header)
        + "\n".join(body)
        + ("\n## Fehlgeschlagen\n\n" + "\n".join(failed) + "\n" if failed else ""),
        encoding="utf-8",
    )
    print(f"→ {path}")


def cmd_precompute(args: argparse.Namespace) -> int:
    cfg = _yaml(Path(args.config))
    entries = [e for e in cfg["repos"] if not args.only or e["name"] in args.only]
    backend = harness.make_backend()
    print("backend:", harness.settings_summary(backend.settings))
    results = []
    try:
        for entry in entries:
            result = _precompute_one(backend, entry, cfg)
            _write_json(RESULTS / f"{entry['name']}.json", result)
            results.append(result)
    finally:
        backend.close()
    _write_performance(results, cfg.get("budgets_s", {}), "Precompute")
    bad = [r["name"] for r in results if r.get("status") != "succeeded" or r.get("size_problems")]
    jaccard = [r["name"] for r in results if (r.get("robustness") or {}).get("top10_jaccard", 1.0) != 1.0]
    if jaccard:
        print("Robustheit verfehlt (Jaccard ≠ 1,0):", ", ".join(jaccard))
    if bad:
        print("Nicht abnahmefähig:", ", ".join(bad))
    return 1 if bad or jaccard else 0


def cmd_self_analyze(args: argparse.Namespace) -> int:
    cfg = _yaml(Path(args.config))
    url = harness.git_remote(ROOT) or "https://github.com/reposcope/reposcope"
    url = url.removesuffix(".git").replace("git@github.com:", "https://github.com/")
    backend = harness.make_backend(
        data_dir=Path(tempfile.mkdtemp(prefix="reposcope-self-")), local_root=ROOT, database_url=None
    )
    try:
        entry = {
            "name": "self",
            "project_name": "RepoScope (Self-Analyse)",
            "url": url,
            "exports": ["sarif"],
            "presets": [],
        }
        result = _precompute_one(backend, entry, {"criteria": {}}, local=ROOT)
    finally:
        backend.close()
    _write_json(RESULTS / "self.json", result)
    _write_performance([result], cfg.get("budgets_s", {}), "Self-Analyse")
    arch = result.get("arch_findings", [])
    for f in arch:
        print(f"  {f['rule']}: {f['title']} ({f['path']})")
    print(f"ARCH-Findings: {len(arch)}" if arch else "ARCH-Findings: keine (Abnahme 33 erfüllt)")
    return 0 if result.get("status") == "succeeded" and not arch else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reposcope-benchmark")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("benchmark", help="calibrate rules/grading/calibration.json on the benchmark corpus")
    b.add_argument("--repos", default=str(CONFIG_DIR / "repos.yaml"))
    b.add_argument("--out", default=str(CALIBRATION))
    b.add_argument("--language")
    b.add_argument("--limit", type=int)
    p = sub.add_parser(
        "precompute", help="analyse the demo repositories incl. robustness, comparison and exports"
    )
    p.add_argument("--config", default=str(CONFIG_DIR / "precompute.yaml"))
    p.add_argument("--only", nargs="*")
    s = sub.add_parser("self-analyze", help="analyse this repository (dogfooding, Abschnitt 33)")
    s.add_argument("--config", default=str(CONFIG_DIR / "precompute.yaml"))
    args = parser.parse_args(argv)
    return {"benchmark": cmd_benchmark, "precompute": cmd_precompute, "self-analyze": cmd_self_analyze}[
        args.cmd
    ](args)


if __name__ == "__main__":
    raise SystemExit(main())
