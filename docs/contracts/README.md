# Contract Change Requests (CCR)

Domain models, artefact types, the step manifest, the OpenAPI schema, the database schema, the shared UI kit and the
design tokens belong to the backbone (Abschnitt 0.4). A module that needs a change files a CCR here and keeps
working with a local adapter until it is accepted – it never blocks.

- File name: `CCR-NNNN-<short-title>.md` (next free number, zero-padded).
- Copy [`CCR-0000-template.md`](CCR-0000-template.md).
- The backbone owner decides; accepted CCRs are implemented by the backbone and noted in `docs/integration-log.md`.
