"""Deterministic fixture repositories (Abschnitt 18.1).

Repos are built as BARE repositories with git plumbing (``hash-object``, ``update-index --cacheinfo``,
``write-tree``, ``commit-tree``) and a private index file: no working tree, no hooks, no user config, fixed
dates, names and e-mails. Same spec → same commit SHAs on every machine and git version.

Modules add fixture repos in ``tests/fixtures/make_repos.d/<modul>.py`` exporting ``SPECS: tuple[RepoSpec, ...]``.

Usage: ``python -m tests.fixtures.make_repos <target-dir> [name ...]``
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

from tests.fixtures.repo_spec import RepoSpec, Special
from tests.fixtures.repos import (
    fullstack,
    history_hotspot,
    layered_java,
    malicious,
    skeletons,
)


def all_specs() -> dict[str, RepoSpec]:
    specs = [layered_java.SPEC, *fullstack.SPECS, history_hotspot.SPEC, malicious.SPEC, *skeletons.SPECS]
    extensions = Path(__file__).parent / "make_repos.d"
    if extensions.is_dir():
        for file in sorted(extensions.glob("*.py")):
            module_spec = importlib.util.spec_from_file_location(f"fixture_repos_{file.stem}", file)
            if module_spec is None or module_spec.loader is None:
                continue
            module = importlib.util.module_from_spec(module_spec)
            module_spec.loader.exec_module(module)
            specs.extend(getattr(module, "SPECS", ()))
    result: dict[str, RepoSpec] = {}
    for spec in specs:
        if spec.name in result:
            raise ValueError(f"duplicate fixture repo {spec.name}")
        result[spec.name] = spec
    return result


class _Git:
    def __init__(self, git_dir: Path, empty_config: Path, index: Path) -> None:
        self.git_dir = git_dir
        self.env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "HOME": str(empty_config.parent),
            "GIT_CONFIG_GLOBAL": str(empty_config),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_DIR": str(git_dir),
            "GIT_INDEX_FILE": str(index),
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
            "TZ": "UTC",
        }

    def run(self, *args: str, stdin: bytes | None = None, extra: dict[str, str] | None = None) -> str:
        completed = subprocess.run(
            [
                "git",
                "-c",
                "core.autocrlf=false",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "tag.gpgsign=false",
                *args,
            ],
            input=stdin,
            capture_output=True,
            env={**self.env, **(extra or {})},
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {completed.stderr.decode(errors='replace')}")
        return completed.stdout.decode("utf-8", errors="replace").strip()


def build_repo(spec: RepoSpec, target: Path) -> Path:
    """Build ``spec`` as bare repo ``<target>/<name>.git`` (idempotent: an existing repo is rebuilt)."""
    repo = target / f"{spec.name}.git"
    if repo.exists():
        shutil.rmtree(repo, onexc=lambda f, p, _e: (os.chmod(p, 0o700), f(p)))
    repo.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        empty = Path(tmp) / "gitconfig"
        empty.write_text("", encoding="utf-8")
        git = _Git(repo, empty, Path(tmp) / "index")
        git.run("init", "--bare", "--quiet", "--initial-branch", spec.branch, str(repo))
        parent: str | None = None
        side_tip: str | None = None
        for commit in spec.commits:
            for path, content in sorted(commit.changes.items()):
                if content is None:
                    git.run("update-index", "--force-remove", "--", path)
                    continue
                mode = "100644"
                if isinstance(content, Special):
                    if content.kind == "symlink":
                        data, mode = content.value.encode(), "120000"
                    elif content.kind == "bytes":
                        data = content.data
                    elif content.kind == "zeros":
                        data = b"\0" * content.size
                    elif content.kind == "executable":
                        data, mode = content.value.encode(), "100755"
                    else:
                        raise ValueError(f"unknown special entry {content.kind}")
                else:
                    data = content.encode("utf-8")
                blob = git.run("hash-object", "-w", "--stdin", stdin=data)
                git.run("update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")
            tree = git.run("write-tree")
            message = commit.message
            if commit.trailers:
                message += "\n\n" + "\n".join(f"{k}: {v}" for k, v in commit.trailers)
            committer = commit.committer or commit.author
            env = {
                "GIT_AUTHOR_NAME": commit.author.name,
                "GIT_AUTHOR_EMAIL": commit.author.email,
                "GIT_AUTHOR_DATE": commit.date,
                "GIT_COMMITTER_NAME": committer.name,
                "GIT_COMMITTER_EMAIL": committer.email,
                "GIT_COMMITTER_DATE": commit.date,
            }
            if commit.branch:  # side branch: forked from the main tip, main does not move
                base = side_tip or parent
                args = ["commit-tree", tree, *(["-p", base] if base else []), "-F", "-"]
                side_tip = git.run(*args, stdin=(message + "\n").encode("utf-8"), extra=env)
                git.run("update-ref", f"refs/heads/{commit.branch}", side_tip)
                continue
            parents = [parent] if parent else []
            if commit.merge and side_tip:
                parents.append(side_tip)
                side_tip = None
            args = ["commit-tree", tree, *(arg for p in parents for arg in ("-p", p)), "-F", "-"]
            parent = git.run(*args, stdin=(message + "\n").encode("utf-8"), extra=env)
            git.run("update-ref", f"refs/heads/{spec.branch}", parent)
            if commit.tag:
                git.run("tag", commit.tag, parent)
        git.run("symbolic-ref", "HEAD", f"refs/heads/{spec.branch}")
    return repo


def build_all(target: Path, names: Iterable[str] | None = None) -> dict[str, Path]:
    specs = all_specs()
    selected = list(names) if names else sorted(specs)
    return {name: build_repo(specs[name], target) for name in selected}


def head_sha(repo: Path) -> str:
    return subprocess.run(
        ["git", f"--git-dir={repo}", "rev-parse", "HEAD"], capture_output=True, check=True, text=True
    ).stdout.strip()


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/fixture-repos")
    for name, path in build_all(out, sys.argv[2:] or None).items():
        print(f"{name}: {path} {head_sha(path)}")
