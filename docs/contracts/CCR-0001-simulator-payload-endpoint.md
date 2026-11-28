# CCR-0001 – Serve `simulator.payload` over the API

**Requested by:** fe-09 · **Status:** proposed · **Date:** 2026-11-28

## Motivation
FE-09 (Refactoring-Simulator) consumes `simulator.payload` (Abschnitt 14.2, BE-22): candidate edges, baseline and
pre-computed scenarios. The API only serves keys starting with `view.` (`GET /analyses/{aid}/views/{key}`), so the
artefact is unreachable from the frontend. Until then FE-09 derives candidates and metrics itself from
`view.filegraph` (local adapter `frontend/src/features/simulator/sim.ts`, same procedure as specified for BE-22).

## Exact change
Either expose the artefact as a view key or add a dedicated endpoint:

```diff
 # app/api/routers/analyses.py
+@router.get("/analyses/{aid}/simulator", responses={200: {"model": SimulatorPayload}})
+def simulator(aid: str, request: Request, backend: BackendDep) -> Response:
+    return _view(request, backend, _ready(backend, aid), Key.SIMULATOR_PAYLOAD)
```

plus the MSW handler and fixture `simulator.json` (`make fixtures-frontend`).

## Affected modules
BE-22 (producer), FE-09 (consumer). Parity vectors: `tests/fixtures/expected/be-22/simulator_vectors.json`
should also be exported to the frontend so `sim.ts` can be checked against them.

## Migration
Additive endpoint; regenerate the OpenAPI snapshot and API client (`make api-client`). FE-09 then prefers the
payload's candidates/scenarios and keeps `sim.ts` for live recomputation of arbitrary selections.
