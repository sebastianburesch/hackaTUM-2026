"""Blame the finding's own lines to name the commit that introduced (or last changed) them."""

from collections.abc import Iterable

from app.domain.models.common import CodeSpan
from app.ports.git import BlameOpts, GitError, GitPort

MAX_SPANS = 20
MAX_IGNORE_REVS = 200
IGNORE_FILE = ".git-blame-ignore-revs"


def ignore_revs(git: GitPort, head: str, mass_changes: Iterable[str], known: set[str]) -> tuple[str, ...]:
    """Mass-change commits plus ``.git-blame-ignore-revs`` at HEAD, restricted to commits of the history (an unknown
    revision would make ``git blame`` fail)."""
    revs = set(mass_changes)
    try:
        raw = git.show(head, IGNORE_FILE)
    except GitError:
        raw = None
    if raw:
        for line in raw.decode("utf-8", "replace").splitlines():
            token = line.split("#", 1)[0].strip().lower()
            if token:
                revs.add(token)
    return tuple(sorted(revs & known))[:MAX_IGNORE_REVS]


def blamed_commits(git: GitPort, sha: str, spans: Iterable[CodeSpan], ignore: tuple[str, ...]) -> list[str]:
    """Distinct commits that last touched the lines of ``spans`` at ``sha`` (each path/range blamed once)."""
    seen: set[tuple[str, int, int]] = set()
    commits: list[str] = []
    for span in spans:
        key = (span.path, span.start_line, span.end_line)
        if key in seen:
            continue
        seen.add(key)
        if len(seen) > MAX_SPANS:
            break
        opts = BlameOpts(line_range=(span.start_line, span.end_line), ignore_revs=ignore)
        try:
            lines = git.blame(sha, span.path, opts)
        except (GitError, ValueError):
            continue  # path or range gone at this commit, or an unusable path
        for line in lines:
            if line.commit_sha not in commits and not set(line.commit_sha) <= {"0"}:
                commits.append(line.commit_sha)
    return commits
