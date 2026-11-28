"""Data source shell for OSV (osv.dev) – owned by BE-18 (Abschnitt 13.4, 6).

Implement ``DataSource`` objects here (read-only, timeout, only public package names / CVE IDs) and list them in
``SOURCES``; ``app/bootstrap.py`` registers every entry. Never call the network outside ``fetch``."""

from app.contracts.plugins import DataSource

SOURCES: tuple[DataSource, ...] = ()
