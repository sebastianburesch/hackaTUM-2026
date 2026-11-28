# 0015 – Docker image: generated Dockerfile, tool fragments, tool registry

**Status:** accepted · **Owner:** backbone

## Context
About 20 analysis tools are installed by different modules into one worker image (Abschnitt 19.2) without merge
conflicts in one Dockerfile.

## Decision
- `backend/Dockerfile` is **generated** (`make dockerfile`, `scripts/build_dockerfile.py`) from
  `backend/docker/Dockerfile.in` plus every `backend/tools/<module>.dockerfile-fragment` in module-id order. CI fails
  if the committed file is stale.
- Each fragment pins its tools (`ARG <TOOL>_VERSION`, `ARG <TOOL>_SHA256`, checksum verified) and registers them with
  `register-tool <name> <absolute path> <version>`, which writes `/opt/tools/registry.json` (sorted, deterministic).
  The worker validates every entry once with `--version` at start.
- Targets: `api` (base without analysis tools; git for the snippet fallback) and `worker` (base plus fragments). Both
  run as UID 10001; data volumes are created with that owner; the git hardening is written at build time.
- The worker runs with a read-only root filesystem: tools get `HOME`/`TMPDIR` below `TOOL_SCRATCH_DIR`
  (`/tmp/reposcope-tools`, tmpfs); data lives only in the named volumes.
- nginx resolves the `api` service through Docker DNS per request (`resolver 127.0.0.11`), so recreating the api
  container never leaves the frontend with a stale upstream.
- Base images: `python:3.12-slim-bookworm`, uv copied from `ghcr.io/astral-sh/uv` (pinned version).

## Consequences
Modules never edit the same file. The CI builds all three images; `docker compose config` validates the stack.
