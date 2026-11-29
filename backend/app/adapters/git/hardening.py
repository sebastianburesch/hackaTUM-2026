"""Git hardening (Abschnitt 8.3): a global gitconfig (``GIT_CONFIG_GLOBAL``, ``GIT_CONFIG_NOSYSTEM=1``) that
disables hooks, submodules, LFS smudging, symlinks and every protocol except HTTPS.

[VERIFIZIEREN] Options checked against git 2.4x documentation (git-config(1)):
- ``core.hooksPath`` points to an EMPTY directory we own (portable; ``/dev/null`` does not exist on Windows)
- ``core.symlinks=false`` checks symlinks out as plain text files
- ``protocol.allow=never`` + ``protocol.https.allow=always`` (git ≥ 2.12)
- ``submodule.recurse=false``, ``fetch.recurseSubmodules=false``
- ``transfer.fsckObjects=true``
- ``filter.lfs.*`` neutralized, ``GIT_LFS_SKIP_SMUDGE=1``
"""

import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

GITCONFIG_TEMPLATE = """\
[core]
\thooksPath = {hooks}
\tsymlinks = false
\tfsmonitor = false
\tprotectNTFS = true
\tprotectHFS = true
\tautocrlf = false
\tlongpaths = true
[protocol]
\tallow = never
[protocol "https"]
\tallow = always
[submodule]
\trecurse = false
[fetch]
\trecurseSubmodules = false
[transfer]
\tfsckObjects = true
[filter "lfs"]
\tsmudge = cat
\tprocess =
\trequired = false
[safe]
\tdirectory = *
[advice]
\tdetachedHead = false
[init]
\tdefaultBranch = main
[gc]
\tauto = 0
[maintenance]
\tauto = false
"""

ASKPASS_SH = """#!/bin/sh
# Prints only the configured token (never logs it). Username prompts get the conventional token user.
case "$1" in
  Username*) printf '%s' "x-access-token" ;;
  *) printf '%s' "${REPOSCOPE_GIT_TOKEN:-}" ;;
esac
"""


@dataclass(frozen=True)
class GitHardening:
    config_file: Path
    hooks_dir: Path
    askpass: Path

    def env(self) -> dict[str, str]:
        return {
            "GIT_CONFIG_GLOBAL": str(self.config_file),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_LFS_SKIP_SMUDGE": "1",
            "GIT_ASKPASS": str(self.askpass),
            "GIT_OPTIONAL_LOCKS": "0",
        }


def _write_if_changed(path: Path, text: str) -> None:
    """Write only on change, so a pre-built directory works on a read-only root filesystem (worker image)."""
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.write_text(text, encoding="utf-8")


def install_hardening(directory: Path) -> GitHardening:
    """Write the gitconfig, an empty hooks directory and the askpass helper into ``directory`` (idempotent).
    In the image this is ``/opt/reposcope``; in development a directory below the data root."""
    directory.mkdir(parents=True, exist_ok=True)
    hooks = directory / "empty-hooks"
    hooks.mkdir(exist_ok=True)
    for leftover in hooks.iterdir():
        raise RuntimeError(f"hooks directory must stay empty, found {leftover}")
    config = directory / "gitconfig"
    hooks_value = hooks.as_posix()
    _write_if_changed(config, GITCONFIG_TEMPLATE.format(hooks=hooks_value))
    bin_dir = directory / "bin"
    bin_dir.mkdir(exist_ok=True)
    askpass = bin_dir / ("askpass.sh" if sys.platform != "win32" else "askpass.cmd")
    if sys.platform == "win32":
        askpass.write_text(
            '@echo off\r\nif "%~1"=="" exit /b 0\r\necho %REPOSCOPE_GIT_TOKEN%\r\n', encoding="utf-8"
        )
    else:
        _write_if_changed(askpass, ASKPASS_SH)
        executable = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        if askpass.stat().st_mode & executable != executable:
            askpass.chmod(askpass.stat().st_mode | executable)
    os.environ.pop("GIT_DIR", None)
    return GitHardening(config_file=config, hooks_dir=hooks, askpass=askpass)
