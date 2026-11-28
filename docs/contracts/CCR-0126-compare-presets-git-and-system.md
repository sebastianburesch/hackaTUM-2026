# CCR-0126 – Resolve compare presets with the mirror; enable system comparisons

**Requested by:** be-26 · **Status:** partially accepted (integrator, 2026-11-28: preset resolution applied; system comparisons still open) · **Date:** 2026-11-28

## Motivation
1. `POST /projects/{pid}/comparisons` resolves a preset side via `presets(None, head_sha)` (`_resolve_side` in
   `app/api/routers/operations.py`). Presets need the GitPort (first-parent commit before the cut-off, tags), so
   with `git=None` BE-26 can only return unavailable presets and every preset comparison fails with 422 –
   although `GET /compare-presets` (which passes the mirror's GitPort) lists them as available.
2. `create_comparison` returns 501 for `system=true` ("provided by BE-26"). `app.comparison.compare` already works
   for any two analyses (rename map skipped when `git` is `None`); only the pairing of system analyses is missing.
3. `ComparisonContext` gained an optional `locale: str = "de"` (additive) for the reasoning text; the handler
   does not know the user's locale yet.

## Exact change
```diff
 # app/api/routers/operations.py · _resolve_side
-        resolved = next((p for p in presets(None, head_sha) if p.id == side.preset), None)
+        repo = backend.metadata.projects.repository(pid, repo_key) if repo_key else None
+        mirror = backend.mirrors.path_for(backend.mirror_source(repo)) if repo else None
+        git = backend.git(mirror) if mirror is not None and (mirror / "HEAD").exists() else None
+        resolved = next((p for p in presets(git, head_sha) if p.id == side.preset), None)
```
System: resolve both sides as system analyses (latest succeeded system analysis at/before each date) and enqueue
the same `compare` job; `ComparisonContext.git = None`.

## Affected modules
Backbone (API router), BE-26, FE-10.

## Migration
No schema change; regenerate nothing. FE-10 preset buttons then work end-to-end.
