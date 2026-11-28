# Module documentation

Each module documents its implementation in `docs/modules/<module-id>.md` (owned by the module, see
`docs/ownership.yaml`): implemented steps and keys, tools and versions, heuristics with their module ADRs, known
limitations and test coverage. The profile (Steckbrief) in `IMPLEMENTATION_GUIDE_V2.md`, Teil II, is the
specification; the `MODULE.md` in each step package points to it.

## Where a module plugs in

| What | Where |
|---|---|
| Pipeline steps | `backend/app/steps/<package>/` – export `STEPS` (and `LANGUAGE_PLUGINS` for language modules); the stub of each step is replaced automatically |
| Step configuration | its pre-created block in `backend/pipeline.yaml` |
| Finding rules, metrics, grading | `backend/rules/{catalog,metrics,grading}/<module>.yaml` |
| Text templates | `backend/rules/templates/<package>/{de,en}/*.j2` |
| Tools in the worker image | `backend/tools/<module-id>.dockerfile-fragment`, then `make dockerfile` |
| Data sources | `backend/app/adapters/datasources/<source>.py` (`SOURCES`) |
| Worker job handlers | `backend/app/worker/handlers/<handler>.py` (pre-created shells) |
| Renderers | `backend/app/renderers/<format>/` (`RENDERERS`) |
| Frontend feature | `frontend/src/features/<feature>/` (`FeatureModule` in `index.ts`), locales `frontend/src/locales/*/<feature>.json` |
| Tests | `backend/tests/unit/<package>/`, `backend/tests/integration/<package>/`, `frontend/src/features/<feature>/*.test.tsx` |

Develop against the fixture artefacts (`backend/tests/fixtures/artifacts/`) and the MSW fixtures
(`frontend/src/mocks/fixtures/`); run `make test-module M=<id>`.
