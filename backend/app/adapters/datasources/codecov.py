"""Data source for Codecov – owned by BE-17 (Abschnitt 13.4, 6).

Public Codecov API v2, one commit per request:
``GET https://api.codecov.io/api/v2/{service}/{owner}/repos/{repo}/commits/{sha}/`` → ``totals.coverage`` (percent),
``totals.lines``, ``totals.hits`` [VERIFIZIEREN: checked 2026-11-28 against a public repository; unknown commits
answer 404 ``No Commit matches the given query``]. Only public repositories, no token, read-only, 5 s timeout, no
redirects. The stored snapshot keeps the commit ID, timestamp, state and totals only – author data from the response
is dropped (2.5)."""

import json
import re
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel

from app.contracts.plugins import DataSource

API = "https://api.codecov.io/api/v2"
SERVICES = frozenset({"github", "gitlab", "bitbucket"})
MAX_RESPONSE = 1024 * 1024
_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,100}(?:/[A-Za-z0-9_.\-]{1,100}){0,4}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


def commit_url(service: str, owner: str, repo: str, sha: str) -> str:
    if service not in SERVICES:
        raise ValueError(f"unsupported Codecov service {service!r}")
    for value in (owner, repo):
        if not _NAME.match(value) or ".." in value:
            raise ValueError("invalid repository name")
    if not _SHA.match(sha):
        raise ValueError("invalid commit SHA")
    return f"{API}/{service}/{quote(owner, safe='')}/repos/{quote(repo, safe='')}/commits/{sha}/"


def reduce_response(content: bytes) -> dict[str, object]:
    document = json.loads(content)
    totals = document.get("totals") or None
    return {
        "commitid": document.get("commitid"),
        "timestamp": document.get("timestamp"),
        "state": document.get("state"),
        "totals": (
            {key: totals.get(key) for key in ("coverage", "lines", "hits", "misses", "partials")}
            if isinstance(totals, dict)
            else None
        ),
    }


class CodecovSource:
    id = "codecov"

    def fetch(self, query: BaseModel) -> bytes:
        payload = query.model_dump()
        url = commit_url(
            str(payload.get("service")),
            str(payload.get("owner")),
            str(payload.get("repo")),
            str(payload.get("sha")),
        )
        request = Request(url, headers={"User-Agent": "RepoScope/2", "Accept": "application/json"})  # noqa: S310
        try:
            with build_opener(_NoRedirect()).open(request, timeout=5) as response:
                content = response.read(MAX_RESPONSE + 1)
        except HTTPError as exc:
            if exc.code == 404:
                return json.dumps({"commitid": payload.get("sha"), "totals": None}, sort_keys=True).encode()
            raise
        if len(content) > MAX_RESPONSE:
            raise ValueError("Codecov response too large")
        return json.dumps(reduce_response(content), sort_keys=True).encode()


SOURCES: tuple[DataSource, ...] = (CodecovSource(),)
