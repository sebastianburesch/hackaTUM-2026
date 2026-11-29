"""Permalinks (Abschnitt 16.3): always with SHA, never with a branch. Path segments URL-encoded individually.

- GitHub: ``https://github.com/{owner}/{repo}/blob/{sha}/{path}#L{start}-L{end}`` (one line: ``#L{start}``)
- GitLab: ``https://{host}/{namespace}/{repo}/-/blob/{sha}/{path}#L{start}-{end}`` [VERIFIZIEREN]
- Generic: ``None`` (the UI hides the button)
In system analyses the provider picks the repo via ``span.repo`` and strips the repo prefix from the path.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote

from app.domain.models.common import CodeSpan


@dataclass(frozen=True)
class RepoLocation:
    host: str
    owner: str
    repo: str

    @property
    def kind(self) -> str:
        if self.host == "github.com":
            return "github"
        if self.host == "gitlab.com" or self.host.startswith("gitlab."):
            return "gitlab"
        return "generic"

    @property
    def base(self) -> str:
        owner = "/".join(quote(part, safe="") for part in self.owner.split("/"))
        return f"https://{self.host}/{owner}/{quote(self.repo, safe='')}"


def _encode_path(path: str) -> str:
    return "/".join(quote(segment, safe="") for segment in path.split("/"))


class RepoLinkProvider:
    """``repos`` maps repository key → location; ``""`` is the single repo of a repo analysis."""

    def __init__(self, repos: Mapping[str, RepoLocation]) -> None:
        self._repos = dict(repos)

    def _location(self, repo_key: str) -> RepoLocation | None:
        return self._repos.get(repo_key) or (self._repos.get("") if not repo_key else None)

    def file_url(self, span: CodeSpan) -> str | None:
        location = self._location(span.repo)
        if location is None or location.kind == "generic":
            return None
        path = (
            span.path[len(span.repo) + 1 :]
            if span.repo and span.path.startswith(span.repo + "/")
            else span.path
        )
        encoded = _encode_path(path)
        if location.kind == "github":
            anchor = (
                f"#L{span.start_line}"
                if span.start_line == span.end_line
                else f"#L{span.start_line}-L{span.end_line}"
            )
            return f"{location.base}/blob/{span.commit_sha}/{encoded}{anchor}"
        anchor = (
            f"#L{span.start_line}"
            if span.start_line == span.end_line
            else f"#L{span.start_line}-{span.end_line}"
        )
        return f"{location.base}/-/blob/{span.commit_sha}/{encoded}{anchor}"

    def commit_url(self, repo: str, sha: str) -> str | None:
        location = self._location(repo)
        if location is None or location.kind == "generic":
            return None
        return (
            f"{location.base}/commit/{sha}"
            if location.kind == "github"
            else f"{location.base}/-/commit/{sha}"
        )

    def compare_url(self, repo: str, base: str, head: str) -> str | None:
        location = self._location(repo)
        if location is None or location.kind == "generic":
            return None
        separator = "/compare/" if location.kind == "github" else "/-/compare/"
        return f"{location.base}{separator}{base}...{head}"

    def pull_request_url(self, repo: str, number: int) -> str | None:
        location = self._location(repo)
        if location is None or location.kind == "generic" or number < 1:
            return None
        return (
            f"{location.base}/pull/{number}"
            if location.kind == "github"
            else f"{location.base}/-/merge_requests/{number}"
        )
