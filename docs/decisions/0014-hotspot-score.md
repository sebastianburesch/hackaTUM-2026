# 0014 – Heuristic: hotspot score

**Status:** accepted (heuristic) · **Owner:** backbone, refined by BE-14

## Decision
Hotspot score of a file = percentile rank of its change frequency × percentile rank of its complexity (both in
(0, 1]), following Tornhill (2015). Percentile ranks make the score independent of repository size
(`rules/metrics/evolution.yaml`).

## Consequences
Cited as `heuristic:ADR-0014`; BE-14 owns the time window and the calibration.
