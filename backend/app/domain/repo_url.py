"""Input validation for repository URLs and SHAs (Abschnitt 8.1)."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
"""No leading ``-`` so values are never interpreted as git options [MVP]."""
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


class InvalidRepoUrl(ValueError):
    pass


@dataclass(frozen=True)
class RepoUrl:
    host: str
    owner: str
    """Owner/namespace; GitLab sub-groups are joined with ``/``."""
    repo: str

    @property
    def url(self) -> str:
        return f"https://{self.host}/{self.owner}/{self.repo}"

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.repo}"


def parse_repo_url(raw: str, allowed_hosts: frozenset[str]) -> RepoUrl:
    """Only ``https://``, allow-listed hosts, no credentials, no port, no query/fragment.
    A trailing ``.git`` and ``/`` are removed."""
    text = raw.strip()
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise InvalidRepoUrl(f"not a URL: {raw!r}") from exc
    if parts.scheme != "https":
        raise InvalidRepoUrl("only https:// URLs are allowed")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise InvalidRepoUrl("credentials in the URL are not allowed")
    if parts.port is not None:
        raise InvalidRepoUrl("ports are not allowed")
    if parts.query or parts.fragment:
        raise InvalidRepoUrl("query strings and fragments are not allowed")
    host = (parts.hostname or "").lower()
    if host not in allowed_hosts:
        raise InvalidRepoUrl(f"host {host!r} is not in ALLOWED_GIT_HOSTS")
    path = parts.path.strip("/")
    path = path.removesuffix(".git")
    segments = [s for s in path.split("/") if s]
    if len(segments) < 2:
        raise InvalidRepoUrl("URL must contain owner and repository")
    if host != "gitlab.com" and not host.startswith("gitlab.") and len(segments) != 2:
        raise InvalidRepoUrl("URL must be https://<host>/<owner>/<repo>")
    for segment in segments:
        if not SEGMENT_RE.match(segment):
            raise InvalidRepoUrl(f"invalid path segment {segment!r}")
    return RepoUrl(host=host, owner="/".join(segments[:-1]), repo=segments[-1])


def is_sha(value: str) -> bool:
    return bool(SHA_RE.match(value))


def validate_sha(value: str) -> str:
    if not is_sha(value):
        raise ValueError(f"not a 40-character lowercase hex SHA: {value!r}")
    return value


def validate_repo_key(value: str) -> str:
    if not REPO_KEY_RE.match(value):
        raise ValueError("repo key must match ^[a-z0-9][a-z0-9_-]{0,31}$")
    return value


def default_repo_key(repo: RepoUrl) -> str:
    key = re.sub(r"[^a-z0-9_-]+", "-", repo.repo.lower()).strip("-_")[:32] or "repo"
    return key if key[0].isalnum() else f"r{key}"[:32]
