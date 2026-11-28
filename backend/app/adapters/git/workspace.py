"""Workspace lifecycle (Abschnitt 8.4): ``/data/workspaces/<job_id>/{checkout,scratch,out}``.

Checkout via ``git worktree add --detach``, then read-only (``chmod -R a-w``); always removed afterwards.
A janitor deletes orphaned workspaces at worker start.
"""

import os
import shutil
import stat
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from app.ports.git import GitError
from app.ports.tools import ToolInvocation, ToolName, ToolRunner

_WRITE_BITS = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH


def _set_writable(root: Path, writable: bool) -> None:
    for current, dirs, files in os.walk(root):
        for name in (*dirs, *files):
            path = Path(current) / name
            if path.is_symlink():
                continue
            mode = path.stat().st_mode
            path.chmod(mode | stat.S_IWUSR if writable else mode & ~_WRITE_BITS)
    mode = root.stat().st_mode
    root.chmod(mode | stat.S_IWUSR if writable else mode & ~_WRITE_BITS)


def _force_rmtree(path: Path) -> None:
    def onerror(func: Callable[..., object], target: str, _exc: object) -> None:
        os.chmod(target, stat.S_IWUSR | stat.S_IRUSR | stat.S_IXUSR)
        func(target)

    if path.exists():
        shutil.rmtree(path, onexc=onerror)


class Workspace:
    """Implements the ``Worktrees`` port for one job."""

    def __init__(
        self, tools: ToolRunner, root: Path, job_id: str, mirror: Path | None, *, timeout_s: int = 900
    ) -> None:
        self._tools = tools
        self.root = root.resolve() / job_id
        self._mirror = mirror.resolve() if mirror is not None else None
        self._timeout = timeout_s
        for sub in ("checkout", "scratch", "out"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        self._counter = 0

    @property
    def mirror(self) -> Path | None:
        return self._mirror

    @property
    def out(self) -> Path:
        return self.root / "out"

    def _git(self, *args: str) -> None:
        if self._mirror is None:
            raise GitError("workspace without mirror cannot check out")
        out = self._tools.run(
            ToolInvocation(
                tool=ToolName.GIT,
                args=(f"--git-dir={self._mirror}", *args),
                cwd=self._mirror,
                timeout_s=self._timeout,
            )
        )
        if out.exit_code != 0:
            raise GitError(
                f"git {args[0]} failed ({out.exit_code}): {out.stderr[-2000:].decode(errors='replace')}"
            )

    @contextmanager
    def checkout(self, sha: str) -> Iterator[Path]:
        if len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
            raise GitError(f"invalid sha {sha!r}")
        path = self.root / "checkout" / sha
        if path.exists():
            _set_writable(path, True)
            _force_rmtree(path)
        self._git("worktree", "add", "--detach", "--force", str(path), sha)
        try:
            _set_writable(path, False)
            yield path
        finally:
            _set_writable(path, True)
            with suppress(GitError):
                self._git("worktree", "remove", "--force", str(path))
            _force_rmtree(path)
            with suppress(GitError):
                self._git("worktree", "prune")

    def scratch(self, name: str) -> Path:
        self._counter += 1
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)[:80]
        directory = self.root / "scratch" / f"{self._counter:04d}-{safe}"
        directory.mkdir(parents=True, exist_ok=False)
        return directory

    def cleanup(self) -> None:
        checkout = self.root / "checkout"
        if checkout.exists():
            _set_writable(checkout, True)
        _force_rmtree(self.root)
        if self._mirror is not None:
            with suppress(GitError):
                self._git("worktree", "prune")


def janitor(root: Path, active_job_ids: Iterable[str]) -> list[Path]:
    """Delete workspaces whose job is no longer running (called at worker start)."""
    active = set(active_job_ids)
    removed: list[Path] = []
    if not root.exists():
        return removed
    for workspace in sorted(root.iterdir()):
        if workspace.is_dir() and workspace.name not in active:
            checkout = workspace / "checkout"
            if checkout.exists():
                _set_writable(checkout, True)
            _force_rmtree(workspace)
            removed.append(workspace)
    return removed
