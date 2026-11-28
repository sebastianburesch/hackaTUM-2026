"""The only implementation that starts processes (Abschnitt 8.2).

- binaries only from the ``ToolRegistry`` (unknown tools → exception)
- argument list, ``shell=False``, sanitized environment
- ``cwd`` and absolute path arguments must lie inside the job workspace, the mirror cache or the rules dir
- timeout kills the whole process group; output is capped while streaming
"""

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from app.adapters.tools.registry import ToolRegistry
from app.ports.tools import (
    PathNotAllowed,
    ToolInvocation,
    ToolName,
    ToolNotAvailable,
    ToolOutput,
    ToolOutputTooLarge,
    ToolTimeout,
)

BASE_PATH = "/opt/tools/bin:/usr/local/bin:/usr/bin:/bin"
FORBIDDEN_EXTRA_ENV = frozenset(
    {"PATH", "HOME", "TMPDIR", "LD_PRELOAD", "LD_LIBRARY_PATH", "GIT_CONFIG_GLOBAL"}
)
_WINDOWS_PASSTHROUGH = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROGRAMDATA")
_CHUNK = 64 * 1024


def sanitized_environment(
    *,
    scratch: Path,
    git_env: Mapping[str, str],
    proxies: Mapping[str, str],
    tool_dirs: Sequence[Path],
) -> dict[str, str]:
    """Exactly the variables of Abschnitt 8.2 (plus the minimum Windows needs to start processes)."""
    home, tmp, gopath = scratch / "home", scratch / "tmp", scratch / "go"
    for directory in (home, tmp, gopath):
        directory.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": BASE_PATH,
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONHASHSEED": "0",
        "GOTOOLCHAIN": "local",
        "GOFLAGS": "-mod=mod",
        "GOPATH": str(gopath),
        "npm_config_ignore_scripts": "true",
        **dict(git_env),
        **dict(proxies),
    }
    if sys.platform == "win32":  # development only; the worker image is Linux
        for key in _WINDOWS_PASSTHROUGH:
            if key in os.environ:
                env[key] = os.environ[key]
        system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        env["PATH"] = os.pathsep.join([*(str(d) for d in tool_dirs), str(Path(system_root) / "System32")])
        env["TEMP"] = env["TMP"] = str(tmp)
        env["USERPROFILE"] = str(home)
    return env


class SubprocessToolRunner:
    def __init__(
        self,
        registry: ToolRegistry,
        *,
        allowed_roots: Sequence[Path],
        scratch: Path,
        git_env: Mapping[str, str],
        proxies: Mapping[str, str] | None = None,
    ) -> None:
        self._registry = registry
        self._roots = tuple(Path(r).resolve() for r in allowed_roots)
        self._scratch = scratch
        self._git_env = dict(git_env)
        self._proxies = dict(proxies or {})

    def version(self, tool: ToolName) -> str | None:
        entry = self._registry.get(tool)
        return entry.version if entry is not None else None

    def _inside_roots(self, path: Path) -> bool:
        resolved = path.resolve()
        return any(resolved == root or root in resolved.parents for root in self._roots)

    def _check_paths(self, inv: ToolInvocation) -> None:
        if not self._inside_roots(inv.cwd):
            raise PathNotAllowed(f"cwd {inv.cwd} is outside the allowed roots")
        for arg in inv.args:
            candidates = [arg]
            if arg.startswith("-") and "=" in arg:
                candidates.append(arg.split("=", 1)[1])
            for candidate in candidates:
                if candidate and Path(candidate).is_absolute() and not self._inside_roots(Path(candidate)):
                    raise PathNotAllowed(f"path argument {candidate!r} is outside the allowed roots")

    def run(self, inv: ToolInvocation) -> ToolOutput:
        entry = self._registry.get(inv.tool)
        if entry is None:
            raise ToolNotAvailable(inv.tool)
        self._check_paths(inv)
        env = sanitized_environment(
            scratch=self._scratch,
            git_env=self._git_env,
            proxies=self._proxies,
            tool_dirs=(entry.path.parent,),
        )
        for key, value in inv.extra_env.items():
            if key in FORBIDDEN_EXTRA_ENV:
                raise PathNotAllowed(f"extra_env may not override {key}")
            env[key] = value
        argv = [str(entry.path), *entry.prefix_args, *inv.args]
        windows = sys.platform == "win32"
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if windows else 0
        started = time.monotonic()
        # The context manager closes all pipes and reaps the process, also on timeout/overflow (no fd leaks in
        # long-running workers).
        with subprocess.Popen(
            argv,
            cwd=str(inv.cwd),
            env=env,
            stdin=subprocess.PIPE if inv.stdin_bytes is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            creationflags=creationflags,
            start_new_session=not windows,
        ) as process:
            stdout, stderr, overflow = self._collect(process, inv)
        duration_ms = int((time.monotonic() - started) * 1000)
        if overflow == "timeout":
            raise ToolTimeout(inv.tool, inv.timeout_s)
        if overflow == "size":
            raise ToolOutputTooLarge(inv.tool, inv.max_output_bytes)
        return ToolOutput(
            exit_code=process.returncode,
            stdout=stdout,
            stderr=stderr,
            duration_ms=duration_ms,
            tool_version=entry.version,
        )

    def _collect(
        self, process: "subprocess.Popen[bytes]", inv: ToolInvocation
    ) -> tuple[bytes, bytes, str | None]:
        buffers: dict[str, list[bytes]] = {"stdout": [], "stderr": []}
        sizes = {"stdout": 0, "stderr": 0}
        overflow = threading.Event()

        def pump(name: str) -> None:
            stream = getattr(process, name)
            while True:
                chunk = stream.read(_CHUNK)
                if not chunk:
                    break
                sizes[name] += len(chunk)
                if sizes["stdout"] + sizes["stderr"] > inv.max_output_bytes:
                    overflow.set()
                    break
                buffers[name].append(chunk)

        threads = [threading.Thread(target=pump, args=(n,), daemon=True) for n in ("stdout", "stderr")]
        for thread in threads:
            thread.start()
        if inv.stdin_bytes is not None and process.stdin is not None:
            try:
                process.stdin.write(inv.stdin_bytes)
            except BrokenPipeError:
                pass
            finally:
                process.stdin.close()
        deadline = time.monotonic() + inv.timeout_s
        reason: str | None = None
        while process.poll() is None:
            if overflow.is_set():
                reason = "size"
                break
            if time.monotonic() > deadline:
                reason = "timeout"
                break
            time.sleep(0.01)
        if reason is not None:
            self._kill_group(process)
        for thread in threads:
            thread.join(timeout=5)
        if overflow.is_set():
            reason = "size"
        return b"".join(buffers["stdout"]), b"".join(buffers["stderr"]), reason

    @staticmethod
    def _kill_group(process: "subprocess.Popen[bytes]") -> None:
        if sys.platform == "win32":
            taskkill = ["taskkill", "/F", "/T", "/PID", str(process.pid)]  # Windows dev hosts only
            subprocess.run(taskkill, capture_output=True, check=False)
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
