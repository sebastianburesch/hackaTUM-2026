"""EPSS scores (FIRST) for CVE IDs – owned by BE-18 (Abschnitt 13.4, 9.7).

``GET https://api.first.org/data/v1/epss?cve=<id,id,…>`` in batches of 50 CVE IDs (the API returns at most 100 rows
per page; verified against the public API, 2026-11). Only CVE IDs leave the worker."""

import re
from urllib.parse import quote

from pydantic import BaseModel

from app.adapters.datasources.osv import canonical, http_json
from app.contracts.plugins import DataSource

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


SOURCES: tuple[DataSource, ...] = (EpssSource(),)
