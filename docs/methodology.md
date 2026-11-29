# Methodology

Scaffold owned by the backbone; each module fills in its section (Abschnitt 6). The in-app methodology page
(FE-11) is generated from `view.methodology`; this document is the reviewer-facing long form.

## Principles
- **Determinism:** identical input (repository state, configuration, rules, tool versions) produces byte-identical
  artefacts. Canonical JSON, half-up rounding to 6 digits, seeded sampling, a clock frozen to the analysed commit.
- **Safety:** no repository code is ever executed. Git runs hardened (no hooks, filters, foreign transports), tools run
  through the `ToolRunner` with timeouts and output limits, the worker has a read-only root filesystem and no
  capabilities.
- **Traceability:** every finding consists of facts with a metric, a value, a threshold and a source; every fact
  points to code (`CodeSpan`) and to a permalink on the analysed commit.
- **The LLM never ranks and never invents facts.** Without an LLM the app is fully functional (text templates).

## Grading
Six dimensions (modularity, analysability, modifiability, testability, security, knowledge – the last one in
addition to ISO/IEC 25010), grades A–E, overall grade capped by the weakest dimension. Details: BE-21.

## Metrics, thresholds and sources
One section per module (BE-01 … BE-27): metric definitions, thresholds with literature or `heuristic:ADR-NNNN`, tool
and version. The machine-readable catalogue lives in `backend/rules/metrics/*.yaml` and
`backend/rules/literature.yaml`.

## Coverage and limitations
Which languages are analysed at which tier, import-resolution rate, skipped steps and their effect on the grade
(BE-24).
