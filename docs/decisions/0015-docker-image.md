# 0015 – Docker image: worker tools, tool registry

**Status:** accepted · **Owner:** backbone

## Context
About 20 analysis tools are installed by different modules into one worker image (Abschnitt 19.2) without merge
conflicts in one Dockerfile.

## Decision
- `backend/Dockerfile` is maintained by hand. (During the parallel build it was rendered from a template plus one
  tool fragment per module; that generator was removed afterwards and the rendered file kept as the source.)
- Each tool section of the `worker` stage pins its tools (`ARG <TOOL>_VERSION`, `ARG <TOOL>_SHA256`, checksum verified) and registers them with
  `register-tool <name> <absolute path> <version>`, which writes `/opt/tools/registry.json` (sorted, deterministic).
  The worker validates every entry once with `--version` at start.
- Targets: `api` (base without analysis tools; git for the snippet fallback) and `worker` (base plus analysis tools). Both
  run as UID 10001; data volumes are created with that owner; the git hardening is written at build time.
- The worker runs with a read-only root filesystem: tools get `HOME`/`TMPDIR` below `TOOL_SCRATCH_DIR`
  (`/tmp/reposcope-tools`, tmpfs); data lives only in the named volumes.
- nginx resolves the `api` service through Docker DNS per request (`resolver 127.0.0.11`), so recreating the api
  container never leaves the frontend with a stale upstream.
- Base images: `python:3.12-slim-bookworm`, uv copied from `ghcr.io/astral-sh/uv` (pinned version).

## Consequences
The CI builds all three images; `docker compose config` validates the stack.
