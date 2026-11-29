# Agent task – Finding birth certificate

**For:** one implementing agent · **Base branch:** `dev/full-implementation` · **Work branch:** `feat/finding-origin`
**Date:** 2026-11-29 · **Status:** ready to implement

You implement the whole feature end to end (backend, API, frontend, tests). Read this file completely before writing
code. It reflects the repository **after** the "rework after review" commits (`49751bc`, `3237989`): English only,
no Methodology/History/Action-plan pages, "Findings & Actions" page with LLM actions, timeline backend kept.

## 1. What to build

For a finding, answer **when did it go wrong, in which commit, through which PR** – shown in the finding drawer.

Acceptance:

1. `GET /api/v1/analyses/{aid}/findings/{fingerprint}/origin` returns a `FindingOrigin` (model in 3.2).
2. The finding drawer shows a **"Birth certificate"** section right after the **Code** section: short SHA with commit
   link, date, author, PR number with link, a status/confidence badge; for a window: "between `a1b2c3d` (date) and
   `e4f5a6b` (date)" plus up to 5 candidate commits; for `not_applicable`/`unknown`: one muted sentence.
3. Never invent a commit: history-derived findings → `not_applicable`; nothing found → `unknown` or
   `predates_history`.
4. Deterministic and offline: the same request gives identical JSON; no network calls (PR numbers come from commit
   subjects only).
5. No extra pipeline cost: nothing is added to the analysis run.

Non-goals: precomputing origins in the pipeline, origins in exports (PDF/PPTX/SARIF) or the VS Code extension,
GitHub/GitLab API lookups, re-running steps to bisect, attributing drift series to commits, any effect on ranking,
scores or actions.

## 2. Where it goes, and why

**Decision: an on-request service next to `CompareService`, not a pipeline step.**

- Precedent: `backend/app/services/compare.py` computes a comparison on request from **stored snapshot artifacts
  plus the optional git mirror**, caches it in-process, and never enqueues or persists anything. Origins have the same
  shape: all inputs are already stored (`repo.snapshots`, per-snapshot `findings/<step>`, `history.commits`), only
  `git blame` on a few lines is added.
- The review asked to cut run time ("Specke gezielt dort ab, wo wir performance gewinnen können"); a pipeline step
  would blame hundreds of findings per run that nobody opens. On request, only opened findings are traced.
- The only consumer is the drawer.
- Trade-off (accepted): blame needs the mirror (`BackendDeps._git_of` in `backend/app/bootstrap.py` returns `None`
  once it was evicted, `REPO_CACHE_TTL_DAYS`). Then the service degrades to the snapshot window built from stored
  artifacts and says so (`mirror_missing`). Precomputing for exports is a later decision.

**File map** (create = new, edit = existing):

| Layer | File | |
|---|---|---|
| Contract record | `docs/contracts/CCR-0141-finding-origin.md` | create – one CCR for all contract changes below, status `proposed` |
| Model | `backend/app/domain/models/origins.py` | create |
| Logic (pure, no I/O except the passed GitPort) | `backend/app/origins/__init__.py` (`OriginContext`, `trace`), `classify.py`, `window.py`, `pinpoint.py`, `pulls.py` | create – package mirrors `backend/app/comparison/` |
| Service | `backend/app/services/origins.py` | create – `OriginService`, copy the structure and LRU cache of `CompareService` |
| Wiring | `backend/app/bootstrap.py` | edit – `@cached_property origins` next to `compare` |
| API | `backend/app/api/routers/analyses.py` | edit – new endpoint next to `finding_detail` (line ~262) |
| Git port | `backend/app/ports/git.py`, `backend/app/adapters/git/cli_git.py` | edit – `BlameOpts.ignore_revs`, `merged_by` (3.4); also every fake/in-memory `GitPort` used in tests |
| Links | `backend/app/ports/services.py` (`LinkProvider`), `backend/app/adapters/links/providers.py` | edit – `pull_request_url` |
| API client | `packages/api-client/*` | regenerate with `make api-client`, never edit by hand |
| Query hook | `frontend/src/lib/queries.ts` | edit – `useFindingOrigin` + `queryKeys.findingOrigin` |
| UI | `frontend/src/features/finding-drawer/OriginSection.tsx`, `FindingDrawer.tsx` | create / edit – render after the Code `<Section>` |
| Texts | `frontend/src/locales/en/finding-drawer.json` | edit – `origin.*` keys (English only, there is no `de` any more) |
| Mocks | `frontend/src/mocks/handlers.ts`, `backend/scripts/export_frontend_fixtures.py` | edit – handler for `…/findings/:fp/origin`; record it next to `finding/<fp>` (line ~137) |
| Docs | `docs/modules/be-14.md` (section "Finding origins"), `docs/integration-log.md` | edit – short bullets |

Do **not** add a `StepSpec`, an artifact key or a `pipeline.yaml` block. Do not use the `drawerSections` slot
(`frontend/src/app/contracts.ts`): it is for *other* features adding to the drawer; the drawer's own sections live in
`FindingDrawer.tsx`. `docs/ownership.yaml` is already stale after the rework (`--check` fails) – not your task; work on
`feat/finding-origin`, not a `mod/*` branch.

## 3. Design

### 3.1 Inputs (all through `StoredAnalysisReader`, like `CompareService._reader`)

| Input | How |
|---|---|
| the finding | `backend.metadata.findings.get(aid, fingerprint)` → `(rank, Finding)`; 404 if missing |
| producing step | `Finding.module_id` + `rule_id` → the step whose `findings/<step_id>` at HEAD contains the fingerprint (`reader.keys("findings/*")`) |
| snapshots | `reader.maybe("repo.snapshots", SnapshotList)` – oldest → newest, HEAD last (≤ 12, `pipeline.yaml`) |
| findings per snapshot | `reader.at(sha).maybe(f"findings/{step_id}", FindingList)` – only snapshot-scope steps have them |
| commits | `reader.maybe("history.commits", CommitLog)` – full history, merges excluded, `files`, `author_id`, `is_mass_change`, `subject` |
| git | `git_for(analysis)` → `GitPort | None` |
| links | `links_for(analysis)` → `LinkProvider` |

Repository analyses only (`analysis.kind == "repo"`); a system analysis → `ValidationFailed`, as in `CompareService`.

### 3.2 Model (`backend/app/domain/models/origins.py`)

```python
OriginNote = Literal[
    "history_derived",        # finding describes history (hotspot, ownership, …) → not_applicable
    "mirror_missing",         # no git mirror: window only, no blame
    "multiple_candidates",    # several commits fit the window
    "mass_change_only",       # only a formatting/mass commit fits
    "renamed_in_window",      # a file of the finding was renamed inside the window
    "last_worsened",          # threshold finding: commit that last grew it, not necessarily the crossing one
    "reintroduced",           # present earlier, gone, back again – birth = start of the current run
    "no_pr_in_subject",       # merge/squash subject has no PR number (e.g. GitLab: number is in the body)
]


class PullRef(Model):
    number: int = Field(ge=1)
    url: str | None


class OriginCommit(Model):
    sha: Sha
    date: AwareDatetime
    author_id: str            # pseudonym from CommitRecord – NEVER an e-mail (BlameLine.author_email must not leak)
    subject: str              # cut to 200 characters
    url: str | None


class FindingOrigin(Model):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{16}$")
    status: Literal["exact", "window", "predates_history", "not_applicable", "unknown"]
    method: Literal["snapshot_blame", "blame", "snapshot_window", "tool"] | None = None
    confidence: Literal["low", "medium", "high"] | None = None
    commit: OriginCommit | None = None              # status exact
    window: tuple[OriginCommit | None, OriginCommit] | None = None   # (last snapshot without, first snapshot with)
    candidates: tuple[OriginCommit, ...] = ()       # status window, ≤ 5, newest first
    merge_commit: OriginCommit | None = None        # first-parent commit that brought `commit` into HEAD's line
    pr: PullRef | None = None
    notes: tuple[OriginNote, ...] = ()              # sorted; the frontend turns codes into text
```

No free-text in the response: the UI renders `status`, `method` and `notes` through i18n keys.

### 3.3 Method per producing step (`classify.py`)

One explicit table `step_id → method`. A unit test iterates `STEP_SPECS` (`backend/app/contracts/steps.py`) and fails
for any step that provides `findings/*` and is not in the table. Current state (verified 2026-11-29):

| Scope | Steps | Method |
|---|---|---|
| snapshot (18) | `analyze.architecture_conformance`, `analyze.module_api`, `analyze.cycles`, `analyze.coupling`, `analyze.erosion`, `analyze.duplication`, `analyze.lint.{ruff,pmd,checkstyle,biome,shellcheck,hadolint,editorconfig}`, `analyze.curated_rules`, `analyze.coding_standard`, `analyze.style_consistency`, `analyze.tests`, `analyze.contracts` | `snapshot_blame` (window, then blame inside it) |
| head, line rules | `analyze.security.sast`, `analyze.security.config`, `analyze.dead_code`, `analyze.entity_leak`, `analyze.security.deps`, `analyze.outdated`, `analyze.licenses` | `blame` at HEAD |
| head, threshold rules | `analyze.complexity_findings`, `analyze.god_class`, `analyze.cohesion`, `analyze.concerns` | `blame` at HEAD + note `last_worsened` |
| history-derived | `analyze.hotspots`, `analyze.change_coupling`, `analyze.blast_radius`, `analyze.ownership`, `analyze.conway`, `analyze.system`, `analyze.change_amplification`, `analyze.szz`, `analyze.rework`, `analyze.many_cooks` | `not_applicable` + `history_derived` |
| tool knows it | `analyze.security.secrets` | `tool`: `primary_span.commit_sha` is the first leak commit (`backend/app/steps/security/secrets.py:186`) |

### 3.4 Algorithm

**Window (`window.py`, snapshot-scope only, needs no git):**
1. Walk the snapshots from HEAD backwards while the fingerprint is in that snapshot's `findings/<step_id>`.
   `first_with` = oldest snapshot of that unbroken run, `last_without` = the one before it (or `None`).
2. Present again further back after a gap → note `reintroduced`.
3. Candidate commits = commits of `history.commits` with `last_without.date < committer_date ≤ first_with.date`
   that touch a path of `Finding.all_spans` (also `FileChange.old_path`), newest first. A rename in the window → note
   `renamed_in_window`.
4. No `last_without` and no blame result → `predates_history`.

**Pinpoint (`pinpoint.py`, needs git):**
1. Lines = the finding's own spans (`Finding.all_spans`; for a cycle these are the import lines of its edges). Blame
   each (path, line range) **once** at `first_with.sha` (snapshot method) or at HEAD (blame method) with
   `BlameOpts(line_range=…, ignore_revs=<is_mass_change SHAs + .git-blame-ignore-revs>)`. Cache blames per
   (sha, path, range) inside the request.
2. Blamed commits ∩ window (snapshot method) or all blamed commits (blame method); the newest one is the birth.
   One plausible commit → `exact`; several fitting the window with no clear newest → `window` + `multiple_candidates`;
   only a mass commit → keep it, `confidence = low`, note `mass_change_only`.
3. Confidence: `high` = exact via snapshot_blame or tool; `medium` = exact via blame, or `last_worsened`; `low` =
   window, rename, mass change.
4. Map every SHA to its `CommitRecord` (author_id, date, subject). A SHA not in `history.commits` (merge, or outside)
   → use `GitPort.commit_meta(sha)` for date/subject and `author_id(email)` from `app/domain/ids.py` for the
   pseudonym (the same function `repository.history` uses).

**PR (`pulls.py`):**
1. `GitPort.merged_by(head, sha) -> str | None` (new): `git rev-list --first-parent --ancestry-path <sha>..<head>`,
   take the oldest entry; returns `None` when `sha` itself is on the first-parent chain (squash, rebase, direct push).
   `merge_commit` = that commit, else the birth commit itself.
2. Parse the subject of `merge_commit` (cut to 1 000 chars first; anchored regexes only):
   - `^Merge pull request #(\d+) from ` (GitHub merge)
   - `\(#(\d+)\)\s*$` (GitHub squash/rebase)
   - otherwise no PR; if `merge_commit` is a merge → note `no_pr_in_subject`.
3. URL: `LinkProvider.pull_request_url(repo, number)` (new) – GitHub `…/pull/N`, GitLab `…/-/merge_requests/N`,
   else `None`. Commit URLs via the existing `commit_url`.

**Git port additions (`cli_git.py`):** `ignore_revs` → one `--ignore-rev <sha>` per entry (validate each with
`validate_sha` from `app/domain/repo_url.py`); `merged_by` → arguments as above, SHAs validated, no shell. Run
`make canary` afterwards (hardened git).

### 3.5 Service and endpoint

```python
# backend/app/services/origins.py
class OriginService:
    def __init__(self, index, store, metadata_findings, git_for, links_for) -> None: ...
    def origin(self, analysis: AnalysisRecord, fingerprint: str) -> FindingOrigin: ...   # LRU 256 per (aid, fp)
```

```python
# backend/app/api/routers/analyses.py
@router.get("/analyses/{aid}/findings/{fingerprint}/origin", response_model=FindingOrigin)
def finding_origin(aid: str, fingerprint: str, backend: BackendDep) -> FindingOrigin:
    """When, in which commit and through which PR the finding appeared (computed on request, cached)."""
    return backend.origins.origin(_ready(backend, aid), fingerprint)
```

Unknown fingerprint → `Problem(404, …)` like `finding_detail`. Limit work per request: at most 20 spans blamed,
at most 50 candidate commits considered.

### 3.6 Frontend

- `useFindingOrigin(aid, fingerprint)` in `frontend/src/lib/queries.ts`, same options as `useFinding` (`immutable`),
  its own query so the rest of the drawer never waits for it.
- `OriginSection.tsx`: uses the drawer's `Section` pattern (export `Section` from `FindingDrawer.tsx` or move it to a
  small shared file inside the feature), UI kit from `frontend/src/ui` / `ui/shadcn`, tokens only, no hard-coded
  colours or strings. Loading → `LoadingState rows={1}`; error → one muted line, never an error block that hides
  the drawer.
- Rendering per status: `exact` → commit row (+ merge/PR row); `window` → range sentence + candidate list;
  `predates_history` / `not_applicable` / `unknown` → one sentence from `origin.status.*`; each note → one hint from
  `origin.note.*`. Author: show `author_id` the same way the Team page shows authors (check
  `frontend/src/features/team/`).
- Keys in `finding-drawer.json` under `origin`: `title` ("Birth certificate"), `status.*`, `method.*`,
  `confidence.*`, `note.*`, `between`, `candidates`, `mergedIn`, `pr`.

## 4. Tests

Backend (`backend/tests/unit/origins/`, `backend/tests/integration/api/`):

1. **Classification completeness** – every `findings/*` producer in `STEP_SPECS` is mapped (3.3).
2. **Window** – pure function over hand-built snapshot finding lists: unbroken run, gap (`reintroduced`), present
   since the oldest snapshot.
3. **Subject parsing** – table: GitHub merge, squash `(#13)`, GitLab `See merge request …` (no PR), no match,
   10 000-character subject.
4. **Git-backed trace** – build a repo with `build_repo` (`backend/tests/fixtures/make_repos.py`) and `CliGit`, as
   `backend/tests/unit/repository/test_repository.py` does. History:
   1. initial code; 2. commit adds import A → B; 3. commit on branch `feature` adds B → A, merged with `--no-ff` and
   subject `Merge pull request #12 from dev/feature`; 4. commit adds a hard-coded secret; 5. squash-style commit
   `Add order export (#13)` adds a long function; 6. reformat commit listed in `.git-blame-ignore-revs` touches it.
   `RepoSpec` is linear today: add the smallest **additive** extension to `backend/tests/fixtures/repo_spec.py` /
   `make_repos.py` (e.g. an optional `branch` on `Commit` plus a `merge` marker) and check that existing fixture repos
   are byte-identical afterwards (`make fixtures` shows no diff).
   Expected: cycle line → commit 3, `merge_commit` = the merge, `pr.number = 12`; long function → commit 5 (not 6),
   `pr.number = 13`, note `last_worsened`; a line from commit 1 → commit 1 or `predates_history`, never later.
   Pass synthetic `Finding`s and snapshot lists into `trace` – do not run the whole pipeline for this test.
5. **No mirror** – same inputs with `git = None` → snapshot finding gives `window` + `mirror_missing`, head finding
   gives `unknown` + `mirror_missing`.
6. **API** – in `tests/integration/api/test_api.py`: origin of the top finding is 200 and validates as
   `FindingOrigin`; unknown fingerprint → 404; second call returns identical JSON.

Frontend (`frontend/src/features/finding-drawer/drawer.test.tsx`): one test each for `exact` (commit + PR link),
`window` (range + candidates) and `not_applicable` (one sentence), against the MSW handler.

Gate before you report done: `make check` green, `make canary` green, `make api-client` leaves no diff after
regeneration, `make fixtures-frontend` re-recorded (offline mode).

## 5. Rules

- Do not commit or push unless the user asks. Small Conventional Commits when asked (`feat(origins): …`).
- English everywhere (code, texts, docs).
- No new dependencies, no network, no LLM.
- Never store or return e-mail addresses; only `author_id` pseudonyms.
- If a contract does not fit, extend the CCR file instead of working around it.

## 6. Known limits (write them into `docs/modules/be-14.md`)

- Blame names the last change of a line; for threshold findings this is "last worsened", not the crossing commit.
- Only ≤ 12 snapshots: windows are coarse; blame narrows them, structural findings without good spans stay `window`.
- Squash and rebase merges keep the PR number but lose the commits inside it.
- Structural fingerprints change when entities are renamed; the finding then looks newer (`renamed_in_window`).
- GitLab merge-request numbers live in the commit body, which `history.commits` does not store → no PR for GitLab
  merges.
- After the mirror is evicted, only snapshot windows remain (`mirror_missing`).
