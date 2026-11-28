# ruff: noqa: PT009 – unittest style so the pure tests run without pytest
"""Smoke test of the in-process harness on the ``layered-java`` fixture repo (needs the backend environment:
``cd backend && uv run python -m unittest discover ../tools/benchmark``; skipped without it)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import harness
    from cli import _precompute_one, _sub_rating_specs

    from tests.fixtures.make_repos import all_specs, build_repo
except ImportError as exc:  # pragma: no cover – plain Python without backend deps
    harness = None  # type: ignore[assignment]
    SKIP = str(exc)
else:
    SKIP = ""


@unittest.skipIf(harness is None, f"backend environment not available: {SKIP}")
class HarnessTest(unittest.TestCase):
    def test_fixture_repo_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = build_repo(all_specs()["layered-java"], root / "repos")
            backend = harness.make_backend(
                data_dir=root / "data",
                pipeline=harness.benchmark_pipeline(root / "pipeline.yaml"),
                local_root=root / "repos",
                offline_mode=True,
                database_url=None,
            )
            try:
                entry = {
                    "name": "lj",
                    "url": "https://github.com/reposcope-fixtures/layered-java",
                    "exports": ["sarif"],
                    "presets": [],
                }
                result = _precompute_one(backend, entry, {"criteria": {"min_loc": 10**9}}, local=repo)
                self.assertEqual(result["status"], "succeeded", result)
                self.assertGreater(result["loc"], 0)
                self.assertTrue(result["size_problems"])  # the tiny fixture misses the 300k LOC criterion
                self.assertIn("ARCH-001", result["finding_rules"])
                self.assertEqual(result["exports"], {"sarif": "202"})
                self.assertEqual(result["robustness"]["top10_jaccard"], 1.0)
                self.assertIn("rerun_wall_s", result)
                steps = {s["step_id"] for s in result["steps"]}
                self.assertIn("analyze.scores", steps)
                self.assertNotIn(
                    "analyze.timeline", {s["step_id"] for s in result["steps"] if s["status"] == "succeeded"}
                )

                run = harness.Run(
                    result["project_id"], backend.metadata.analyses.get(result["analysis_id"]), 0
                )
                sample = harness.sample(
                    backend, run, url=entry["url"], language="java", size_class="S", name="lj"
                )
                self.assertTrue(sample.units["unit_complexity"])
                self.assertTrue(sample.dimensions)
                ids = {s["metric_id"] for s in _sub_rating_specs()}
                self.assertTrue(ids & set(sample.metrics), "sub-rating values reach the calibration")
            finally:
                backend.close()


if __name__ == "__main__":
    unittest.main()
