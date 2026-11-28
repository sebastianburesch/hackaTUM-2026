# CCR-0002 – Deterministic serialization of `frozenset` fields (Abschnitt 2.2)

**Requested by:** be-14 (agent 2, found during integration) · **Status:** proposed · **Date:** 2026-11-28

## Motivation
`SyntaxFile.capabilities` is a `frozenset[Capability]`. Pydantic serializes a set in iteration order, which for
strings depends on `PYTHONHASHSEED`. `canonical_json` therefore produces **different bytes for the same model** in
different processes:

```
PYTHONHASHSEED=1 → "capabilities":["cognitive","imports","http_calls",...]
PYTHONHASHSEED=2 → "capabilities":["http_calls","field_access","endpoints",...]
```

Consequences: `make fixtures` rewrites every `syntax.files.json` on each run (noise in every integration commit),
the content hash of `syntax.files` – and every step cache key downstream of it – changes between workers, and once
real language plugins run, the byte-identical report requirement (2.2, determinism test) is at risk.

## Exact change
Serialize sets sorted, in one place (`app/domain/canonical.py`, `normalize`), e.g.

```diff
 def normalize(value: Any) -> Any:
+    if isinstance(value, (set, frozenset)):
+        return sorted(normalize(v) for v in value)
```

and make sure `to_jsonable` routes `model_dump(mode="python")` output through it (or add a
`field_serializer` that sorts `capabilities` in `SyntaxFile`).

## Affected modules
Backbone (canonical JSON); producers of `syntax.files` (BE-02…BE-07). No consumer changes.

## Migration
`make fixtures` once; content hashes of `syntax.files` change once, then stay stable.
