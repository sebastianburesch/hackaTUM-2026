# ruff: noqa: PT009 – unittest style so the pure tests run without pytest
"""Unit tests of the pure OPS-01 parts (no backend needed): ``python -m unittest discover tools/benchmark``."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from calibrate import (
    MIN_SYSTEMS,
    SystemSample,
    build_calibration,
    calibrated_points,
    percentile_of,
    risk_profile,
    weighted_quantiles,
)
from performance import aggregate, check_budgets, markdown


def system(i: int, *, value: float, units: list[tuple[float, int]] | None = None) -> SystemSample:
    return SystemSample(
        name=f"s{i}",
        url=f"https://github.com/o/s{i}",
        language="java" if i % 2 else "typescript",
        size_class="M",
        sha=f"{i:040d}",
        loc=1000 + i,
        units={"unit_complexity": units or [(1, 90), (i + 1, 10)], "unit_size": [(10, 100)]},
        metrics={"grading.cycle_code_share": value},
        dimensions={"modularity": 50.0 + i},
    )


class CalibrationTest(unittest.TestCase):
    def test_every_system_has_equal_weight_regardless_of_size(self) -> None:
        # System A: one huge simple unit; system B: one small complex unit. Equal weight → median between them.
        big = [(1, 100_000)]
        small = [(50, 10)]
        self.assertEqual(weighted_quantiles([big, small], [0.5, 0.51]), [1, 50])

    def test_loc_weighting_inside_a_system(self) -> None:
        units = [(1, 70), (5, 10), (10, 10), (30, 10)]
        self.assertEqual(weighted_quantiles([units], [0.70, 0.80, 0.90]), [1, 5, 10])

    def test_risk_profile_is_cumulative(self) -> None:
        profile = risk_profile([(1, 50), (15, 30), (60, 20)], {"moderate": 10, "high": 20, "very_high": 50})
        self.assertEqual(profile, {"moderate": 0.5, "high": 0.2, "very_high": 0.2})

    def test_points_split_systems_5_30_30_30_5(self) -> None:
        values = [i / 100 for i in range(101)]  # 0.00 … 1.00
        points = calibrated_points(values, lower_better=True, source="benchmark:x")
        assert points is not None
        self.assertEqual([p["x"] for p in points], [0.0, 0.05, 0.35, 0.65, 0.95, 1.0])
        self.assertEqual([p["rating"] for p in points], [5.5, 4.5, 3.5, 2.5, 1.5, 0.5])
        higher = calibrated_points(values, lower_better=False, source="benchmark:x")
        assert higher is not None
        self.assertEqual([p["rating"] for p in higher], [0.5, 1.5, 2.5, 3.5, 4.5, 5.5])
        self.assertEqual([p["x"] for p in higher], [0.0, 0.05, 0.35, 0.65, 0.95, 1.0])

    def test_too_few_or_constant_values_keep_the_heuristic(self) -> None:
        self.assertIsNone(calibrated_points([0.1] * 30, lower_better=True, source="s"))
        self.assertIsNone(calibrated_points([0.1, 0.2], lower_better=True, source="s"))

    def test_percentile_better_than(self) -> None:
        self.assertEqual(percentile_of(0.1, [0.0, 0.2, 0.3, 0.4], lower_better=True), 0.75)
        self.assertEqual(percentile_of(0.1, [0.0, 0.2, 0.3, 0.4], lower_better=False), 0.25)

    def test_build_is_deterministic_and_complete(self) -> None:
        systems = [system(i, value=i / 20) for i in range(MIN_SYSTEMS + 2)]
        specs = [
            {
                "id": "cycle_code_share",
                "metric_id": "grading.cycle_code_share",
                "kind": "piecewise_linear",
                "points": [{"x": 0, "rating": 5.5}, {"x": 0.8, "rating": 0.5}],
            },
            {
                "id": "missing",
                "metric_id": "grading.nothing",
                "kind": "piecewise_linear",
                "points": [{"x": 0, "rating": 1}],
            },
        ]
        one = build_calibration(systems, specs, config_hash="h", generated_on="2026-11-28")
        two = build_calibration(list(reversed(systems)), specs, config_hash="h", generated_on="2026-11-28")
        self.assertEqual(one, two)
        self.assertTrue(str(one["calibration_id"]).startswith("bench-"))
        self.assertEqual(set(one["risk_thresholds"]), {"unit_complexity", "unit_size"})  # type: ignore[arg-type]
        sub = one["sub_ratings"]["cycle_code_share"]  # type: ignore[index]
        self.assertEqual(sub["direction"], "lower_is_better")
        self.assertTrue(all(p["source"] == f"benchmark:{one['calibration_id']}" for p in sub["points"]))
        self.assertIn("missing", one["skipped"])  # type: ignore[operator]
        self.assertIn("dimension:modularity", one["distributions"])  # type: ignore[operator]


class PerformanceTest(unittest.TestCase):
    rows = (
        {"step_id": "parse.java", "module": "be-03", "status": "succeeded", "duration_ms": 4000},
        {"step_id": "parse.java", "module": "be-03", "status": "cached", "duration_ms": 10},
        {"step_id": "explain.report", "module": "be-24", "status": "succeeded", "duration_ms": 500},
    )

    def test_aggregate_and_budgets(self) -> None:
        steps = aggregate(self.rows)
        self.assertEqual(steps[0]["step_id"], "parse.java")
        self.assertEqual((steps[0]["total_ms"], steps[0]["runs"], steps[0]["cached"]), (4010, 2, 1))
        self.assertEqual(check_budgets(steps, {"parse.*": 3, "*": 60}), ["`parse.*`: 4.0 s > Budget 3 s"])

    def test_markdown(self) -> None:
        text = markdown(
            "artemis", {"sha": "a" * 40, "loc": 312000, "wall_s": 600, "steps": self.rows}, {"*": 1800}
        )
        self.assertIn("312.000 LOC", text)
        self.assertIn("10.0 min", text)
        self.assertIn("alle eingehalten", text)


if __name__ == "__main__":
    unittest.main()
