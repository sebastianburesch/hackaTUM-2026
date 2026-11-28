# 0012 – Heuristic: noise band for trends

**Status:** accepted (heuristic) · **Owner:** backbone, refined by BE-21/OPS-01

## Decision
Score changes within **±3 % relative** are shown as "unverändert" (`within_noise`), so small metric jitter never flips
a trend arrow (`rules/grading/noise.yaml`).

## Consequences
Cited as `heuristic:ADR-0012`; to be replaced by a measured band from the robustness check and the benchmark.
