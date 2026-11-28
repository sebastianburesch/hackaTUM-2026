"""``analyze.security.config``: ``trivy config`` for Dockerfiles, Kubernetes, Terraform, Helm, CloudFormation and
Azure ARM with the check bundle embedded in the pinned binary (``--skip-check-update``: no download, reproducible).

JSON output instead of SARIF (deviation from the Steckbrief, same content): it carries the check severity, title and
resolution directly. Ansible is excluded from the misconfiguration scanners (playbook evaluation is not needed for
the checks we report). ``SEC-005`` grouped per check and file; checks below ``min_severity`` stay metrics only."""

import json
from collections import defaultdict
from typing import Any

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import grouped_anchor
from app.domain.ids import file_id, repo_id
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.inventory import FileInventory
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult, ToolUnavailableError
from app.ports.tools import ToolFailed, ToolInvocation, ToolName
from app.steps.security._common import SecurityStep

SCANNERS = "dockerfile,kubernetes,terraform,helm,cloudformation,azure-arm"
SEVERITY_RANK = {"UNKNOWN": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
MAX_OCCURRENCES = 20


class ConfigParams(StepParams):
    min_severity: str = "MEDIUM"
    timeout_s: int = 600


@register_step
class SecurityConfig(SecurityStep):
    id = "analyze.security.config"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    requires = ("inventory.files",)
    provides = ("metrics/analyze.security.config", "findings/analyze.security.config")
    optional = True
    tools = (ToolName.TRIVY,)
    Params = ConfigParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ConfigParams)
        if ctx.tools.version(ToolName.TRIVY) is None:
            raise ToolUnavailableError(ToolName.TRIVY)
        if ctx.workdir is None:
            return StepResult(coverage=self.note("no checkout available", status="not_applicable"))
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        ignore = ctx.workdir / ".trivyignore"
        args: tuple[str, ...] = (
            "config",
            "--format",
            "json",
            "--quiet",
            "--skip-check-update",
            "--disable-telemetry",
        )
        args += ("--cache-dir", "trivy-cache", "--misconfig-scanners", SCANNERS)
        args += ("--ignorefile", str(ignore) if ignore.is_file() else "", str(ctx.workdir))
        output = ctx.tools.run(
            ToolInvocation(tool=ToolName.TRIVY, args=args, cwd=ctx.scratch, timeout_s=params.timeout_s)
        )
        if output.exit_code != 0:
            raise ToolFailed(ToolName.TRIVY, output.exit_code, output.stderr[-4000:])
        report = json.loads(output.stdout or b"{}")
        return self.normalize(ctx, report, {f.path for f in inventory.files}, params)

    def normalize(
        self, ctx: StepContext, report: dict[str, Any], known: set[str], params: ConfigParams
    ) -> StepResult:
        groups: dict[tuple[str, str], list[CodeSpan]] = defaultdict(list)
        checks: dict[str, dict[str, Any]] = {}
        total = high = 0
        for result in report.get("Results", []) or []:
            path = str(result.get("Target", "")).removeprefix("./")
            if path not in known:
                continue
            for item in result.get("Misconfigurations", []) or []:
                if item.get("Status") != "FAIL":
                    continue
                severity = str(item.get("Severity", "UNKNOWN")).upper()
                total += 1
                high += SEVERITY_RANK.get(severity, 0) >= SEVERITY_RANK["HIGH"]
                if SEVERITY_RANK.get(severity, 0) < SEVERITY_RANK.get(params.min_severity.upper(), 2):
                    continue
                check = str(item.get("ID") or item.get("AVDID") or "unknown")
                cause = item.get("CauseMetadata") or {}
                start = int(cause.get("StartLine") or 1)
                end = max(start, int(cause.get("EndLine") or start))
                groups[(check, path)].append(ctx.span(path, LineSpan(start_line=start, end_line=end)))
                checks[check] = item
        builder = ctx.findings.for_step(self)
        for (check, path), spans in sorted(groups.items()):
            item = checks[check]
            ident = file_id(path)
            builder.add(
                rule_id="SEC-005",
                entities=(ident,),
                anchor=grouped_anchor(check, ident),
                occurrences=spans[:MAX_OCCURRENCES],
                facts=(
                    self.fact("misconfig_checks", ident, len(spans), f"{check}: {item.get('Title', '')}"),
                ),
                template_vars={
                    "check": check,
                    "title": str(item.get("Title", check)),
                    "path": path,
                    "n": len(spans),
                    "severity": str(item.get("Severity", "UNKNOWN")).lower(),
                    "resolution": str(item.get("Resolution", ""))[:300],
                },
                tags=("config", check),
            )
        repo = repo_id()
        metrics = self.metrics({("misconfig_count", repo): total, ("misconfig_high_count", repo): high})
        return StepResult(metrics=metrics, findings=builder.build())
