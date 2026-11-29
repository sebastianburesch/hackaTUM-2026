# 0011 – Heuristic: module partition thresholds

**Status:** accepted (heuristic) · **Owner:** backbone, refined by BE-09

## Decision
Directory-based module detection (`rules/grading/model_partition.yaml`): a module holding more than **35 %** of the
code is split one level deeper; a common prefix holding more than **90 %** is skipped; the target band is
**8–30 modules**. These values keep module maps readable for typical service repositories.

## Consequences
Cited as `heuristic:ADR-0011`; BE-09 may change them with a module ADR backed by the benchmark corpus.
