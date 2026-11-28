"""OSV (osv.dev) advisories for public packages – owned by BE-18 (Abschnitt 13.4, 9.7).

One ``fetch`` = one data snapshot: ``POST /v1/querybatch`` for the exact (ecosystem, name, version) triples, then
``GET /v1/vulns/<id>`` for every matched advisory. Only public package names and versions leave the worker. The
response is trimmed to the fields BE-18 needs (aliases, severity, affected ranges, affected symbols) and serialized
canonically, so the snapshot hash only changes when the advisory data changes."""

import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import BaseModel, Field

from app.contracts.plugins import DataSource

USER_AGENT = "RepoMonitor/2"
TIMEOUT_S = 10
OSV_API = "https://api.osv.dev/v1"
BATCH_SIZE = 500
"""osv.dev accepts up to 1000 queries per batch."""
MAX_ADVISORIES = 400
MAX_RESPONSE = 16 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


def http_json(url: str, body: Mapping[str, Any] | None = None, max_bytes: int = MAX_RESPONSE) -> Any:
    """HTTPS-only GET/POST without redirects, bounded response size and timeout."""
    if not url.startswith("https://"):
        raise ValueError("only HTTPS data sources are supported")
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")  # noqa: S310
    with build_opener(NoRedirect()).open(request, timeout=TIMEOUT_S) as response:
        content = response.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise ValueError("data source response too large")
    return json.loads(content)


def canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


class OsvPackage(BaseModel):
    ecosystem: str = Field(min_length=1, max_length=40)
    """OSV ecosystem name (``npm``, ``PyPI``, ``Maven``, ``Go``, ``crates.io``, …)."""
    name: str = Field(min_length=1, max_length=250)
    version: str = Field(min_length=1, max_length=100)


class OsvQuery(BaseModel):
    packages: tuple[OsvPackage, ...]
    """Sorted and unique (the snapshot is keyed by the canonical query)."""


def trim(record: Mapping[str, Any]) -> dict[str, Any]:
    affected = []
    for item in record.get("affected", ()) or ():
        if not isinstance(item, dict):
            continue
        affected.append(
            {
                "package": item.get("package", {}),
                "ranges": item.get("ranges", []),
                "ecosystem_specific": item.get("ecosystem_specific", {}),
                "database_specific": {
                    k: v for k, v in (item.get("database_specific") or {}).items() if k != "source"
                },
            }
        )
    db = record.get("database_specific") or {}
    return {
        "id": record.get("id"),
        "aliases": sorted(record.get("aliases", []) or []),
        "summary": record.get("summary", ""),
        "modified": record.get("modified"),
        "severity": record.get("severity", []) or [],
        "database_specific": {k: db[k] for k in ("severity", "cwe_ids") if k in db},
        "affected": affected,
    }


class OsvSource:
    id = "osv"

    def __init__(self, api: str = OSV_API) -> None:
        self.api = api

    def fetch(self, query: BaseModel) -> bytes:
        parsed = OsvQuery.model_validate(query.model_dump())
        packages = list(parsed.packages)
        results: list[dict[str, Any]] = []
        truncated = False
        for start in range(0, len(packages), BATCH_SIZE):
            chunk = packages[start : start + BATCH_SIZE]
            body = {
                "queries": [
                    {"package": {"ecosystem": p.ecosystem, "name": p.name}, "version": p.version}
                    for p in chunk
                ]
            }
            answer = http_json(f"{self.api}/querybatch", body)
            for package, row in zip(chunk, answer.get("results", []), strict=False):
                truncated = truncated or bool(row.get("next_page_token"))
                ids = sorted(
                    {v["id"] for v in row.get("vulns", []) or [] if isinstance(v, dict) and v.get("id")}
                )
                results.append({**package.model_dump(), "ids": ids})
        wanted = sorted({vid for row in results for vid in row["ids"]})
        if len(wanted) > MAX_ADVISORIES:
            wanted, truncated = wanted[:MAX_ADVISORIES], True
        with ThreadPoolExecutor(max_workers=8) as pool:
            records = list(pool.map(self._advisory, wanted))
        vulns = {record["id"]: record for record in records if record is not None}
        return canonical({"results": results, "vulns": vulns, "truncated": truncated})

    def _advisory(self, vuln_id: str) -> dict[str, Any] | None:
        try:
            return trim(http_json(f"{self.api}/vulns/{quote(vuln_id, safe='')}"))
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise


SOURCES: tuple[DataSource, ...] = (OsvSource(),)
