# CCR-0141 – Finding origin ("birth certificate")

**Requested by:** feat/finding-origin · **Status:** proposed · **Date:** 2026-11-29

## Motivation
For a finding the drawer should answer *when did it go wrong, in which commit, through which PR*. All inputs are
already stored (`repo.snapshots`, per-snapshot `findings/<step>`, `history.commits`); only `git blame` on the
finding's own lines is added, on request and only for opened findings (no pipeline cost).

## Exact change
1. **Model** `app/domain/models/origins.py`: `FindingOrigin`, `OriginCommit`, `PullRef`, `OriginNote` (codes only, no
   free text; `author_id` pseudonyms only, never e-mail addresses).
2. **API** `GET /api/v1/analyses/{aid}/findings/{fingerprint}/origin` → `FindingOrigin` (404 unknown fingerprint,
   422 for system analyses). Computed by `OriginService` (`app/services/origins.py`, LRU 256 per analysis and
   fingerprint, same shape as `CompareService`); logic in the pure package `app/origins/`.
3. **GitPort**: `BlameOpts.ignore_revs` (`--ignore-rev`, SHAs validated) and `merged_by(head, sha)` (first-parent
   commit that merged `sha`, `None` on the first-parent chain).
4. **LinkProvider**: `pull_request_url(repo, number)` – GitHub `…/pull/N`, GitLab `…/-/merge_requests/N`, else `None`.
5. **Import contract**: `app.origins` joins "comparison, origins and renderers import only domain, contracts and
   ports" (`backend/pyproject.toml`).
6. **Test fixtures**: `Commit.branch` / `Commit.merge` in `tests/fixtures/repo_spec.py` (additive; existing fixture
   repos are byte-identical). `scripts/export_frontend_fixtures.py` records `origin/<fp>` for the repo analysis.

No `StepSpec`, no artefact key, no `pipeline.yaml` block; exports and the VS Code extension are unchanged.

## Affected modules
Backbone (ports, adapters, API, bootstrap), BE-14 (documentation of the method), FE-12 (drawer section).

## Migration
Additive. Other `GitPort`/`LinkProvider` implementations must add `merged_by`/`pull_request_url` (the test fake in
`tests/unit/comparison` is updated).
