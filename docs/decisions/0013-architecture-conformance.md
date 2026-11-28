# 0013 – Heuristic: architecture conformance metric

**Status:** accepted (heuristic) · **Owner:** backbone, refined by BE-10

## Decision
Architecture conformance = weight of allowed edges ÷ weight of all edges between modules with an assigned role
(layer, hexagon, feature). Unassigned modules are excluded; edge weight = number of import references
(`rules/metrics/architecture.yaml`).

## Consequences
Cited as `heuristic:ADR-0013`; BE-10 owns role detection and the grading thresholds.
