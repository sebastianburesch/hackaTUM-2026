# 0010 – Heuristic: severity weights and effort cost in the priority function

**Status:** accepted (heuristic, to be calibrated by BE-22/OPS-01) · **Owner:** backbone

## Context
One priority function orders findings in stages 5–7 (`app/domain/priority.py`). It needs weights for severity and a
cost for effort before BE-22 delivers its effort model.

## Decision
Severity weights `info 0.25 · low 0.5 · medium 1 · high 2 · critical 4` (doubling per level); effort cost
`S 1 · M 2 · L 4`, default `M` when no estimate exists. Priority grows with severity, expected score gain and reach and
shrinks with cost; ties are broken by fingerprint (deterministic).

## Consequences
Values are cited as `heuristic:ADR-0010`; BE-22 moves them to `rules/grading/effort.yaml` and documents any change in
a module ADR.
