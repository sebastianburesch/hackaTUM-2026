"""External data sources (Abschnitt 9.7, 13.4). Every source turns one query into one canonical byte payload that
``SnapshottingDataPort`` stores as a data snapshot. Only public package names/versions and CVE IDs leave the worker;
all requests are HTTPS-only, without redirects, with bounded response size and timeout.

- **OSV** (osv.dev, BE-18): ``POST /v1/querybatch`` for the exact (ecosystem, name, version) triples, then
  ``GET /v1/vulns/<id>`` for every matched advisory. The response is trimmed to the fields BE-18 needs (aliases,
  severity, affected ranges, affected symbols) and serialized canonically, so the snapshot hash only changes when
  the advisory data changes.
- **EPSS** (FIRST, BE-18): ``GET https://api.first.org/data/v1/epss?cve=<id,id,…>`` in batches of 50 CVE IDs (the API
  returns at most 100 rows per page; verified against the public API, 2026-11).
- **KEV** (CISA, BE-18): downloads the public catalogue (``known_exploited_vulnerabilities.json``, verified 2026-11)
  and keeps only the requested CVE IDs plus the catalogue version, so the snapshot stays small and query-specific.
- **Package registries** (npm, PyPI, Maven Central, Go module proxy): bounded latest-release metadata requests.
"""

import json
import re
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET

from pydantic import BaseModel, Field

from app.contracts.plugins import DataSource

USER_AGENT = "RepoMonitor/2"
TIMEOUT_S = 10
OSV_API = "https://api.osv.dev/v1"
BATCH_SIZE = 500
"""osv.dev accepts up to 1000 queries per batch."""
MAX_ADVISORIES = 400
MAX_RESPONSE = 16 * 1024 * 1024
MAX_REGISTRY_RESPONSE = 2 * 1024 * 1024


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


# --- EPSS / KEV ------------------------------------------------------------------------------------------

CVE = re.compile(r"^CVE-\d{4}-\d{4,}$")
BATCH = 50


class CveQuery(BaseModel):
    cves: tuple[str, ...]
    """Sorted and unique CVE IDs."""


class EpssSource:
    id = "epss"

    def fetch(self, query: BaseModel) -> bytes:
        cves = sorted({c for c in CveQuery.model_validate(query.model_dump()).cves if CVE.fullmatch(c)})
        scores: dict[str, float] = {}
        dates: set[str] = set()
        for start in range(0, len(cves), BATCH):
            batch = ",".join(cves[start : start + BATCH])
            answer = http_json(f"https://api.first.org/data/v1/epss?cve={quote(batch, safe=',')}&limit=100")
            for row in answer.get("data", []) or []:
                try:
                    scores[str(row["cve"])] = round(float(row["epss"]), 6)
                except (KeyError, TypeError, ValueError):
                    continue
                if isinstance(row.get("date"), str):
                    dates.add(row["date"])
        return canonical({"scores": scores, "model_date": max(dates) if dates else None})


KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"


class KevSource:
    id = "kev"

    def fetch(self, query: BaseModel) -> bytes:
        wanted = {c for c in CveQuery.model_validate(query.model_dump()).cves if CVE.fullmatch(c)}
        catalogue = http_json(KEV_URL)
        listed = sorted(
            {
                str(item.get("cveID"))
                for item in catalogue.get("vulnerabilities", []) or []
                if isinstance(item, dict) and item.get("cveID") in wanted
            }
        )
        return canonical(
            {
                "catalog_version": catalogue.get("catalogVersion"),
                "date_released": catalogue.get("dateReleased"),
                "kev": listed,
            }
        )


# --- package registries ----------------------------------------------------------------------------------


@dataclass
class PackageRegistry:
    id: str
    origin: str
    pattern: str
    resource: Callable[[str], str]
    parse: Callable[[bytes], dict[str, object]]

    def fetch(self, query: BaseModel) -> bytes:
        payload = query.model_dump()
        name = payload.get("name")
        if (
            not isinstance(name, str)
            or len(name) > 250
            or not re.fullmatch(self.pattern, name)
            or ".." in name
        ):
            raise ValueError("invalid public package name")
        if not self.origin.startswith("https://"):
            raise ValueError("only HTTPS registries are supported")
        request = Request(self.origin + self.resource(name), headers={"User-Agent": "RepoMonitor/2"})  # noqa: S310
        try:
            with build_opener(NoRedirect()).open(request, timeout=5) as response:
                content = response.read(MAX_REGISTRY_RESPONSE + 1)
        except HTTPError as exc:
            if exc.code == 404:
                return b'{"latest":null}'
            raise
        if len(content) > MAX_REGISTRY_RESPONSE:
            raise ValueError("registry response too large")
        return json.dumps(self.parse(content), sort_keys=True).encode()


def _parse_npm(content: bytes) -> dict[str, object]:
    info = json.loads(content)
    return {"latest": info.get("version"), "deprecated": bool(info.get("deprecated"))}


def _parse_pypi(content: bytes) -> dict[str, object]:
    info = json.loads(content).get("info", {})
    return {"latest": info.get("version")}


def _maven_resource(package: str) -> str:
    group, artifact = package.split(":")
    return f"/maven2/{group.replace('.', '/')}/{artifact}/maven-metadata.xml"


def _parse_maven(content: bytes) -> dict[str, object]:
    decoded = content.decode("utf-8")
    if re.search(r"<!DOCTYPE|<!ENTITY", decoded, re.IGNORECASE):
        raise ValueError("DTD in Maven metadata")
    root = ET.fromstring(decoded)  # noqa: S314 - DTDs excluded before parsing
    return {"latest": root.findtext("versioning/release") or root.findtext("versioning/latest")}


def _go_resource(path: str) -> str:
    escaped = "".join("!" + c.lower() if c.isupper() else c for c in path)
    return "/" + quote(escaped, safe="/!") + "/@latest"


def _parse_go(content: bytes) -> dict[str, object]:
    return {"latest": json.loads(content).get("Version")}


SOURCES: tuple[DataSource, ...] = (
    OsvSource(),
    EpssSource(),
    KevSource(),
    PackageRegistry(
        "registry-npm",
        "https://registry.npmjs.org",
        r"(?:@[a-z0-9._-]+/)?[a-z0-9._-]+",
        lambda package: "/" + quote(package, safe="") + "/latest",
        _parse_npm,
    ),
    PackageRegistry(
        "registry-pypi",
        "https://pypi.org",
        r"[A-Za-z0-9][A-Za-z0-9._-]*",
        lambda package: "/pypi/" + quote(package, safe="") + "/json",
        _parse_pypi,
    ),
    PackageRegistry(
        "registry-maven",
        "https://repo.maven.apache.org",
        r"[A-Za-z0-9][A-Za-z0-9_.-]*:[A-Za-z0-9][A-Za-z0-9_.-]*",
        _maven_resource,
        _parse_maven,
    ),
    PackageRegistry(
        "registry-go",
        "https://proxy.golang.org",
        r"[A-Za-z0-9.-]+(?:/[A-Za-z0-9_.-]+)+",
        _go_resource,
        _parse_go,
    ),
)
