# CCR-NNNN – <title>

**Requested by:** <module id> · **Status:** proposed | accepted | rejected · **Date:** YYYY-MM-DD

## Motivation
Why the current contract is not enough (concrete use case, which step/view needs it).

## Exact change
The diff of the contract, e.g. the Pydantic model, the catalogue entry, the endpoint or the migration:

```diff
 class Example(Model):
     existing: int
+    new_field: str | None = None
```

## Affected modules
Producers and consumers of the changed contract (from `app/contracts/artifacts.py` and the module profiles).

## Migration
Compatibility (additive/optional fields preferred), fixture updates (`make fixtures`, `make fixtures-frontend`),
OpenAPI/API client regeneration (`make api-client`), DB migration if any.
