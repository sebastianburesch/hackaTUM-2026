"""SARIF 2.1.0 renderer (Steckbrief EX-02).

One run, ``tool.driver.name = PRODUCT_NAME``, rules from the catalogue (``view.methodology``), one result per
finding with ``ruleId``/``ruleIndex``, ``level`` (severity mapping), ``message.text``, a relative
``physicalLocation`` (``uriBaseId`` = repo key in system analyses), ``partialFingerprints`` with the stable
finding fingerprint and ranking ``properties``. Output is canonical JSON: same input ⇒ byte-identical file.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.contracts.plugins import RenderAssets, RenderResult, RenderType
from app.domain.models.common import PRODUCT_NAME, CodeSpan, Severity
from app.domain.models.comparison import Comparison
from app.domain.models.findings import Finding
from app.domain.models.report import Report, ReportRepo
from app.domain.models.views import RuleSummary

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
FINGERPRINT_KEY = "reposcope/v1"
MEDIA_TYPE = "application/sarif+json"
MAX_RELATED = 50
SRCROOT = "SRCROOT"

LEVELS: Mapping[Severity, str] = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "note",
}
# GitHub code scanning reads ``security-severity`` (CVSS-like 0–10) from rule properties; we derive it from the
# highest severity of the rule's findings in this run (heuristic:ex-02, CVSS v3.1 band midpoints).
SECURITY_SEVERITY: Mapping[Severity, str] = {
    Severity.CRITICAL: "9.5",
    Severity.HIGH: "8.0",
    Severity.MEDIUM: "5.5",
    Severity.LOW: "2.0",
    Severity.INFO: "0.0",
}


@dataclass(frozen=True)
class SarifContext:
    """Inputs besides the report, loaded by the ``export_sarif`` handler (renderers never touch the DB)."""

    findings: tuple[Finding, ...] = ()
    rules: tuple[RuleSummary, ...] = ()
    """Rule catalogue from ``view.methodology`` (id, title, one-liner, literature)."""
    help_base_url: str | None = None
    """Absolute base URL of the web UI; rules then get ``helpUri`` = methodology page anchor."""


def _rank_order(report: Report, findings: Sequence[Finding]) -> list[Finding]:
    """Fix-First order: the report's ranked top findings first, then the rest by priority (BE-24 ordering)."""
    by_fp = {f.fingerprint: f for f in findings}
    ranked = [by_fp[fp] for fp in report.top_findings if fp in by_fp]
    seen = {f.fingerprint for f in ranked}
    rest = sorted(
        (f for f in findings if f.fingerprint not in seen), key=lambda f: (-f.priority, f.fingerprint)
    )
    return ranked + rest


class SarifRenderer:
    type: RenderType = "sarif"

    def __init__(self, context: SarifContext | None = None) -> None:
        self.context = context or SarifContext()

    def render(self, model: Report | Comparison, assets: RenderAssets, out: Path) -> RenderResult:
        if not isinstance(model, Report):
            raise ValueError("SARIF exports are only defined for analyses, not comparisons")
        document = self.document(model)
        data = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        out.mkdir(parents=True, exist_ok=True)
        path = out / "report.sarif"
        path.write_bytes(data)
        return RenderResult(path=path, media_type=MEDIA_TYPE, size_bytes=len(data))

    # --- document -----------------------------------------------------------------------------------------
    def document(self, report: Report) -> dict[str, Any]:
        findings = _rank_order(report, self.context.findings)
        is_system = report.meta.kind == "system" or len(report.meta.repos) > 1
        rules = self._rules(findings)
        index = {rule["id"]: i for i, rule in enumerate(rules)}
        results = [self._result(f, rank, index, is_system) for rank, f in enumerate(findings, start=1)]
        run: dict[str, Any] = {
            "tool": {
                "driver": {
                    "name": PRODUCT_NAME,
                    "version": report.meta.pipeline_version,
                    "semanticVersion": report.meta.pipeline_version,
                    "rules": rules,
                    **({"informationUri": self.context.help_base_url} if self.context.help_base_url else {}),
                }
            },
            "automationDetails": {"id": f"{PRODUCT_NAME.lower()}/{self._category(report)}/"},
            "versionControlProvenance": [self._provenance(r, is_system) for r in report.meta.repos],
            "columnKind": "unicodeCodePoints",
            "results": results,
            "properties": {
                "grade": report.overall.grade.value,
                "score": report.overall.score,
                "configHash": report.meta.config_hash,
                "headDate": report.meta.head_date.isoformat().replace("+00:00", "Z"),
                "toolVersions": dict(sorted(report.meta.tool_versions.items())),
                "llmProvider": report.meta.llm_usage.provider if report.meta.llm_usage.enabled else None,
            },
        }
        if is_system:
            run["originalUriBaseIds"] = {
                repo.key: {
                    "uri": f"{quote(repo.key)}/",
                    "uriBaseId": SRCROOT,
                    "description": {"text": f"{repo.url} @ {repo.commit_sha}"},
                }
                for repo in sorted(report.meta.repos, key=lambda r: r.key)
                if repo.key
            }
        return {"$schema": SARIF_SCHEMA, "version": SARIF_VERSION, "runs": [run]}

    @staticmethod
    def _category(report: Report) -> str:
        repos = report.meta.repos
        if report.meta.kind == "system" or len(repos) > 1:
            return "system"
        return (repos[0].key or repos[0].name) if repos else "repo"

    @staticmethod
    def _provenance(repo: ReportRepo, is_system: bool) -> dict[str, Any]:
        entry: dict[str, Any] = {"repositoryUri": repo.url, "revisionId": repo.commit_sha}
        if repo.ref:
            entry["branch"] = repo.ref
        if is_system and repo.key:
            entry["mappedTo"] = {"uriBaseId": repo.key}
        return entry

    # --- rules --------------------------------------------------------------------------------------------
    def _rules(self, findings: Sequence[Finding]) -> list[dict[str, Any]]:
        catalogue = {r.id: r for r in self.context.rules}
        worst: dict[str, Severity] = {}
        first: dict[str, Finding] = {}
        for finding in findings:
            first.setdefault(finding.rule_id, finding)
            current = worst.get(finding.rule_id)
            if current is None or finding.severity.rank > current.rank:
                worst[finding.rule_id] = finding.severity
        rules = []
        for rule_id in sorted(set(catalogue) | set(first)):
            summary = catalogue.get(rule_id)
            example = first.get(rule_id)
            if summary is not None:
                title, dimension, module = summary.title, summary.dimension, summary.module
                description = summary.one_liner or summary.title
                literature = list(summary.literature)
            else:
                assert example is not None  # rule ids come from the catalogue or from findings
                title, dimension, module = example.title, example.dimension.value, example.module_id
                description = example.summary or example.title
                literature = sorted(example.literature)
            rule: dict[str, Any] = {
                "id": rule_id,
                "name": "".join(part.capitalize() for part in rule_id.replace("_", "-").split("-")),
                "shortDescription": {"text": title},
                "fullDescription": {"text": description},
                "help": {
                    "text": description + (f" Literatur: {', '.join(literature)}." if literature else ""),
                },
                "properties": {
                    "dimension": dimension,
                    "module": module,
                    "literature": literature,
                    "tags": sorted({t for t in (dimension, "maintainability") if t}),
                },
            }
            if self.context.help_base_url:
                base = self.context.help_base_url.rstrip("/")
                rule["helpUri"] = f"{base}/methodology#rule-{quote(rule_id)}"
            if dimension == "security" and rule_id in worst:
                rule["properties"]["security-severity"] = SECURITY_SEVERITY[worst[rule_id]]
                rule["properties"]["tags"] = sorted({"security", dimension})
            rules.append(rule)
        return rules

    # --- results ------------------------------------------------------------------------------------------
    def _result(
        self, finding: Finding, rank: int, rule_index: Mapping[str, int], is_system: bool
    ) -> dict[str, Any]:
        spans = finding.all_spans
        primary = finding.primary_span or (spans[0] if spans else None)
        related = [s for s in spans if s != primary][:MAX_RELATED]
        facts = [f.label for f in finding.facts]
        message = finding.title + (f": {finding.summary}" if finding.summary else "")
        if facts:
            message += " (" + "; ".join(facts) + ")"
        overall = next((i for i in finding.impact if i.dimension == "overall"), None)
        result: dict[str, Any] = {
            "ruleId": finding.rule_id,
            "ruleIndex": rule_index[finding.rule_id],
            "kind": "fail",
            "level": LEVELS[finding.severity],
            "message": {"text": message},
            "locations": [self._location(primary, is_system)] if primary is not None else [],
            "partialFingerprints": {FINGERPRINT_KEY: finding.fingerprint},
            "rank": round(min(max(finding.priority, 0.0), 1.0) * 100.0, 1),
            "properties": {
                "dimension": finding.dimension.value,
                "category": finding.category,
                "severity": finding.severity.value,
                "rank": rank,
                "priority": finding.priority,
                "impact": [
                    {
                        "dimension": str(i.dimension),
                        "fromGrade": i.from_grade.value,
                        "toGrade": i.to_grade.value,
                        "deltaScore": round(i.delta_score, 2),
                    }
                    for i in finding.impact
                ],
                "expectedImpactOverall": round(overall.delta_score, 2) if overall is not None else None,
                "effort": finding.effort.value if finding.effort is not None else None,
                "facts": facts,
                "confidence": finding.confidence,
                "isCandidate": finding.is_candidate,
                "entityIds": list(finding.entity_ids),
                "tags": sorted(
                    {finding.dimension.value, finding.category, *finding.tags}
                    | ({"candidate"} if finding.is_candidate else set())
                ),
            },
        }
        if related:
            result["relatedLocations"] = [
                {**self._location(span, is_system), "id": i} for i, span in enumerate(related, start=1)
            ]
        if finding.links.primary:
            result["hostedViewerUri"] = finding.links.primary
        if finding.fix is not None and finding.fix.text:
            result["properties"]["fix"] = finding.fix.text
        return result

    @staticmethod
    def _location(span: CodeSpan, is_system: bool) -> dict[str, Any]:
        path = span.path
        artifact: dict[str, Any] = {}
        if is_system and span.repo:
            # System spans may carry the repo key as path prefix; the URI is relative to the repo's base id.
            path = path.removeprefix(f"{span.repo}/")
            artifact["uriBaseId"] = span.repo
        artifact["uri"] = quote(path, safe="/")
        return {
            "physicalLocation": {
                "artifactLocation": artifact,
                "region": {"startLine": span.start_line, "endLine": max(span.end_line, span.start_line)},
            }
        }
