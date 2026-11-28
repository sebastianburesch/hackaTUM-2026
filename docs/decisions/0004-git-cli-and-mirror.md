# 0004 – Git CLI instead of pygit2; bare mirror in the backbone

**Status:** accepted · **Owner:** backbone

## Context
Repository access must be safe against hostile repositories (Abschnitt 8.3): no hooks, no filters, no
`file://`/`ext::` transports, no credential prompts, bounded size. History analysis needs the full history (churn,
co-change, authors, SZZ, survival), which rules out tarball downloads.

## Decision
- The `GitPort` is implemented with the **git CLI** through the `ToolRunner` (absolute path from the tool registry,
  timeouts, output limits) and a **hardened global gitconfig** (`GIT_CONFIG_GLOBAL`, `GIT_CONFIG_NOSYSTEM=1`, empty
  hooks directory, only https transport, fsmonitor and filters disabled, an askpass helper that only reads a token
  from the environment). pygit2 is not used: it needs native libgit2 builds and offers no stronger isolation.
- A **bare mirror per URL** (`repo-cache`) with an advisory lock is part of the backbone, because every module and
  the fan-out jobs share it; workspaces are `git worktree`s of the mirror, removed after the run (orphans are
  cleaned at worker start).
- The hardening directory is written at image build time and the installer only writes on change, so the worker
  runs with a read-only root filesystem.

## Consequences
The canary test (`tests/canary`) proves that hooks, filters, symlinks out of the tree, submodules and LFS pointers
never execute or escape. Local fixture paths are only allowed with `ALLOW_LOCAL_SOURCES` (tests).
