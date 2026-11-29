"""Pull request number from a commit subject (offline: no GitHub/GitLab API)."""

import re

MAX_SUBJECT = 1000
_GITHUB_MERGE = re.compile(r"^Merge pull request #(\d{1,9}) from ")
_SQUASH = re.compile(r"\(#(\d{1,9})\)\s*$")


def pr_number(subject: str) -> int | None:
    """``Merge pull request #12 from …`` (GitHub merge) or ``… (#13)`` (GitHub squash/rebase); else ``None``.
    GitLab keeps the merge-request number in the body, which is not stored."""
    text = subject[:MAX_SUBJECT].splitlines()[0] if subject else ""
    match = _GITHUB_MERGE.match(text) or _SQUASH.search(text)
    if match is None:
        return None
    number = int(match.group(1))
    return number if number >= 1 else None
