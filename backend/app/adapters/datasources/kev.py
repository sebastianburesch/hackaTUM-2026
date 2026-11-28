"""CISA Known Exploited Vulnerabilities – owned by BE-18 (Abschnitt 13.4, 9.7).

Downloads the public catalogue (``known_exploited_vulnerabilities.json``, verified 2026-11) and keeps only the
requested CVE IDs plus the catalogue version, so the snapshot stays small and query-specific."""

from pydantic import BaseModel

from app.adapters.datasources.epss import CVE, CveQuery
from app.adapters.datasources.osv import canonical, http_json
from app.contracts.plugins import DataSource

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


SOURCES: tuple[DataSource, ...] = (KevSource(),)
