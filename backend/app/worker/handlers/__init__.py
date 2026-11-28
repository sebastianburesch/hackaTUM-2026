"""Handler registry per job type (Abschnitt 12.8). Backbone handlers: analyze, parse_blobs, system,
refresh_check. Module-owned shells: export_* (EX-01…03)."""

from app.worker.context import JobHandler
from app.worker.handlers import (
    analyze,
    export_pptx,
    export_report,
    export_sarif,
    system,
)
from app.worker.handlers.maintenance import handle_parse_blobs, handle_refresh_check

HANDLERS: dict[str, JobHandler] = {
    "analyze": analyze.handle,
    "parse_blobs": handle_parse_blobs,
    "system": system.handle,
    "refresh_check": handle_refresh_check,
    "export_pptx": export_pptx.handle,
    "export_sarif": export_sarif.handle,
    "export_report": export_report.handle,
}
