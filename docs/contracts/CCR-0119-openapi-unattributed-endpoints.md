# CCR-0119 · OpenAPI operations without implementing file (BE-19)

**Status:** proposed · **Module:** BE-19 · **Affected:** BE-19 (producer), BE-20/BE-27 (consumers of `contracts.index`)

## Motivation

The docstring of `SpecEndpoint.implemented_by` says unattributed operations are *ignored by the matcher*. Generated
server code (openapi-generator interfaces, built at compile time) is never in the repository, so real calls against
such specs would be reported as broken (CON-001/SYS-001 false alarms). The `fullstack-*` acceptance also expects a
match against the OpenAPI-only endpoint `GET /api/owners/{id}/visits`, whose `operationId` has no method in the repo.

## Change (docstring only, no schema change)

```diff
 class SpecEndpoint(Model):
     implemented_by: str | None = None
-    """Path of the file implementing the operation (method named like ``operationId``); ``None`` = not
-    attributed, the endpoint is then ignored by the matcher ("lieber kein Vertrag als ein falsch verorteter")."""
+    """Path of the file implementing the operation (method named like ``operationId``); ``None`` = not
+    attributed: the endpoint is located at the operation in the spec file (never at a guessed code file), matches
+    with confidence ≤ 0.8 and is never reported as orphaned."""
```

## Migration

None. Until approved, BE-19 implements the new semantics locally (`app/steps/contracts_flow/matching.py`).
