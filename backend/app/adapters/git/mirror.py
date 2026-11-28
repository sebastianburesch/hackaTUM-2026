"""Bare mirrors (Abschnitt 2.6, BE-01): full history, no partial-clone filter, shared per URL, TTL cache.

The backbone owns mirror management so that git hardening, locking and dedupe live in one place; the
BE-01 step ``repository.fetch`` reads ``repo.head`` from the mirror through the ``GitPort`` (ADR 0004).
"""

import hashlib
import shutil
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path

from app.ports.git import GitError
from app.ports.tools import ToolInvocation, ToolName, ToolRunner

LockFactory = Callable[[str], AbstractContextManager[None]]
"""Advisory lock per mirror key (Postgres ``pg_advisory_lock(hashtext(key))``)."""


class MirrorTooLarge(GitError):
    pass


@dataclass(frozen=True)
class MirrorSource:
    """Where a mirror is cloned from. ``local_path`` is ONLY for test fixtures (file protocol enabled
    explicitly for that clone); production sources are validated https URLs."""

    url: str
    local_path: Path | None = None
    token: str | None = None

    @property
    def key(self) -> str:
        return hashlib.sha256(self.url.encode()).hexdigest()[:24]


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


class MirrorManager:
    def __init__(
        self,
        tools: ToolRunner,
        cache_dir: Path,
        *,
        max_size_bytes: int,
        lock: LockFactory | None = None,
        timeout_s: int = 3600,
    ) -> None:
        self._tools = tools
        self._cache = cache_dir.resolve()
        self._max = max_size_bytes
        self._lock = lock or (lambda _key: nullcontext())
        self._timeout = timeout_s
        cache_dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, source: MirrorSource) -> Path:
        return self._cache / f"{source.key}.git"

    def _git(self, args: tuple[str, ...], cwd: Path, extra_env: dict[str, str] | None = None) -> None:
        out = self._tools.run(
            ToolInvocation(
                tool=ToolName.GIT, args=args, cwd=cwd, timeout_s=self._timeout, extra_env=extra_env or {}
            )
        )
        if out.exit_code != 0:
            message = out.stderr[-2000:].decode("utf-8", errors="replace")
            raise GitError(f"git {args[0]} failed ({out.exit_code}): {message}")

    def ensure(self, source: MirrorSource) -> Path:
        """Clone (``--mirror``) or update (``fetch --prune``) under the advisory lock; enforce the size limit."""
        target = self.path_for(source)
        env = {"REPOSCOPE_GIT_TOKEN": source.token} if source.token else {}
        with self._lock(source.key):
            if not (target / "HEAD").exists():
                if target.exists():
                    shutil.rmtree(target)
                if source.local_path is not None:
                    args: tuple[str, ...] = (
                        "-c",
                        "protocol.file.allow=always",
                        "clone",
                        "--mirror",
                        "--no-hardlinks",
                        "--",
                        str(source.local_path),
                        str(target),
                    )
                else:
                    args = ("clone", "--mirror", "--", source.url, str(target))
                self._git(args, self._cache, env)
            else:
                prefix: tuple[str, ...] = ("-c", "protocol.file.allow=always") if source.local_path else ()
                self._git((*prefix, f"--git-dir={target}", "fetch", "--prune", "origin"), self._cache, env)
            (target / "reposcope-last-used").write_text(str(int(time.time())), encoding="utf-8")
            if _dir_size(target) > self._max:
                shutil.rmtree(target, ignore_errors=True)
                raise MirrorTooLarge(f"mirror exceeds MAX_REPO_SIZE_GB ({self._max} bytes)")
        return target

    def remove(self, source: MirrorSource) -> None:
        with self._lock(source.key):
            shutil.rmtree(self.path_for(source), ignore_errors=True)

    def expire(self, ttl_days: int) -> list[Path]:
        """Delete mirrors not used for ``ttl_days`` (``REPO_CACHE_TTL_DAYS``)."""
        removed = []
        threshold = time.time() - ttl_days * 86400
        for mirror in sorted(self._cache.glob("*.git")):
            marker = mirror / "reposcope-last-used"
            last = int(marker.read_text()) if marker.exists() else int(mirror.stat().st_mtime)
            if last < threshold:
                shutil.rmtree(mirror, ignore_errors=True)
                removed.append(mirror)
        return removed
