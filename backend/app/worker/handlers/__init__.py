"""Handler registry per job type (Abschnitt 12.8). Backbone handlers: analyze, parse_blobs, system,
robustness_check, refresh_check. Module-owned shells: compare (BE-26), export_* (EX-01…03), judge_finding (BE-23)."""

from app.worker.context import JobHandler
from app.worker.handlers import (
    analyze,
    compare,
    export_pptx,
    export_report,
    export_sarif,
    judge_finding,
    system,
)
from app.worker.handlers.maintenance import handle_parse_blobs, handle_refresh_check, handle_robustness_check

HANDLERS: dict[str, JobHandler] = {
    "analyze": analyze.handle,
    "parse_blobs": handle_parse_blobs,
    "system": system.handle,
    "robustness_check": handle_robustness_check,
    "refresh_check": handle_refresh_check,
    "compare": compare.handle,
    "export_pptx": export_pptx.handle,
    "export_sarif": export_sarif.handle,
    "export_report": export_report.handle,
    "judge_finding": judge_finding.handle,
}
