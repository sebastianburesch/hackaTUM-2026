"""Page model of the quality report: plain, pre-formatted data shared by the HTML (→ PDF) and Markdown templates.

Every number is formatted here (``None`` → "–", never 0); every link is a SHA permalink taken from the finding.
"""

import base64
import posixpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.domain.models.comparison import Comparison
from app.domain.models.findings import Finding, RankedFingerprints
from app.domain.models.report import Report
from app.domain.models.scores import GradeImpact, Trend
from app.domain.models.views import FindingCardData, MethodologyView, OverviewView, SecurityView, TimelineView
from app.renderers.report.texts import Texts

TOP_N = 5
FIX_FIRST_N = 20
SHA_RE = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class ReportContext:
    """Inputs besides ``Report``/``Comparison`` and ``RenderAssets``; loaded by the ``export_report`` handler."""

    findings: tuple[Finding, ...] = ()
    ranked: RankedFingerprints | None = None
    overview: OverviewView | None = None
    timeline: TimelineView | None = None
    security: SecurityView | None = None
    methodology: MethodologyView | None = None

    def finding(self, fingerprint: str) -> Finding | None:
        return next((f for f in self.findings if f.fingerprint == fingerprint), None)


def _date(value: datetime | None, locale: str) -> str:
    if value is None:
        return "–"
    return value.strftime("%Y-%m-%d") if locale == "en" else value.strftime("%d.%m.%Y")


def _impact(t: Texts, impact: GradeImpact | None) -> str:
    if impact is None:
        return "–"
    sign = "+" if impact.delta_score >= 0 else ""
    return f"{impact.from_grade.value}→{impact.to_grade.value} ({sign}{t.number(impact.delta_score)})"


def _overall(impacts: Sequence[GradeImpact]) -> GradeImpact | None:
    return next((i for i in impacts if i.dimension == "overall"), impacts[0] if impacts else None)


def _trend(t: Texts, trend: Trend) -> str:
    if trend.delta_score is None:
        return "–"
    if trend.within_noise or trend.direction in (None, "flat"):
        return t("trend_noise")
    return ("▲ " if trend.direction == "up" else "▼ ") + t.number(trend.delta_score)


def _sha_link(url: str | None) -> str | None:
    """Only links that pin a commit SHA are emitted (acceptance: all links with SHA)."""
    return url if url and SHA_RE.search(url) else None


def _permalink(finding: Finding | None) -> str | None:
    if finding is None:
        return None
    return _sha_link(finding.links.primary) or next(
        (_sha_link(s.url) for s in finding.links.spans if _sha_link(s.url)), None
    )


def theme_css(theme: Mapping[str, object]) -> str:
    """``:root`` custom properties from ``pptx-theme.json`` (same names as ``tokens.css``)."""
    colors = theme.get("colors")
    lines = []
    if isinstance(colors, Mapping):
        for name in sorted(colors):
            value = str(colors[name])
            if re.fullmatch(r"#?[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", value):
                lines.append(f"  --{name}: #{value.lstrip('#')};")
    fonts = theme.get("fonts")
    if isinstance(fonts, Mapping):
        for key in ("sans", "mono"):
            if fonts.get(key):
                family = re.sub(r"[^\w \-]", "", str(fonts[key]))
                fallback = "sans-serif" if key == "sans" else "monospace"
                lines.append(f'  --font-{key}: "{family}", {fallback};')
    return ":root {\n" + "\n".join(lines) + "\n}"


def image_data_uri(blob: bytes | None) -> str | None:
    if not blob or not blob.startswith(b"\x89PNG"):
        return None
    return "data:image/png;base64," + base64.b64encode(blob).decode("ascii")


def repo_label(report: Report) -> str:
    repos = report.meta.repos
    if report.meta.kind == "system" or len(repos) > 1:
        return "System: " + ", ".join(r.name for r in repos)
    repo = repos[0] if repos else None
    return f"{repo.owner}/{repo.name}" if repo and repo.owner else (repo.name if repo else "Repository")


def _cards(report: Report, ctx: ReportContext) -> list[FindingCardData]:
    if ctx.overview is not None and ctx.overview.top_findings:
        return list(ctx.overview.top_findings[:TOP_N])
    cards = []
    for rank, fingerprint in enumerate(report.top_findings[:TOP_N], start=1):
        f = ctx.finding(fingerprint)
        if f is None:
            continue
        cards.append(
            FindingCardData(
                fingerprint=f.fingerprint,
                rank=rank,
                rule_id=f.rule_id,
                title=f.title,
                summary=f.summary,
                dimension=f.dimension,
                severity=f.severity,
                is_candidate=f.is_candidate,
                impact=_overall(f.impact),
                effort=f.effort,
                primary_span=f.primary_span,
            )
        )
    return cards


def report_page(report: Report, ctx: ReportContext, images: Mapping[str, bytes], t: Texts) -> dict[str, Any]:
    meta = report.meta
    method = ctx.methodology
    commit_link = next((_sha_link(f.links.commit) for f in ctx.findings if _sha_link(f.links.commit)), None)
    top = []
    for index, card in enumerate(_cards(report, ctx), start=1):
        span = card.primary_span
        top.append(
            {
                "rank": card.rank or index,
                "title": card.title,
                "rule": card.rule_id,
                "candidate": card.is_candidate,
                "dimension": t.dimension(card.dimension),
                "impact": _impact(t, card.impact),
                "effort": card.effort.value if card.effort else "–",
                "location": f"{posixpath.basename(span.path)}:{span.start_line}" if span else "–",
                "link": _permalink(ctx.finding(card.fingerprint)),
            }
        )
    dimensions = [
        {
            "label": t.dimension(d.dimension),
            "not_iso": not d.dimension.is_iso25010,
            "grade": d.grade.value if d.grade else "–",
            "grade_class": f"grade-{d.grade.value.lower()}" if d.grade else "grade-none",
            "score": t.number(d.score),
            "width": round(d.score, 1) if d.score is not None else 0,
            "trend": _trend(t, d.trend),
        }
        for d in report.dimensions
    ]
    teaser = ctx.overview.drift_teaser if ctx.overview is not None else None
    drift_rows = [
        {"metric": d.metric_id, "status": d.status, "delta": t.number(d.delta_vs_baseline)}
        for d in (ctx.timeline.drift if ctx.timeline is not None else ())
        if d.status in ("good", "bad", "emerging_good", "emerging_bad")
    ][:3]
    tools = method.tool_versions if method is not None else meta.tool_versions
    snapshots = method.data_snapshots if method is not None else meta.data_snapshots
    robustness = method.robustness if method is not None and method.robustness else meta.robustness
    llm = meta.llm_usage
    coverage = meta.coverage
    blob = images.get("module_graph") or next(iter(images.values()), None)
    measures = {m.id: m for m in report.plan.measures}
    plan_rows = []
    for step in sorted(report.plan.steps, key=lambda s: s.rank):
        measure = measures.get(step.measure_id)
        if measure is None:
            continue
        plan_rows.append(
            {
                "rank": step.rank,
                "title": measure.title,
                "impact": _impact(t, _overall(measure.expected_impact)),
                "cumulative": _impact(t, _overall(step.cumulative_impact)),
                "effort": measure.effort.value,
                "assumptions": "; ".join(measure.assumptions),
            }
        )
    fix_first = []
    entries = ctx.ranked.fix_first if ctx.ranked is not None else ()
    for entry in entries[:FIX_FIRST_N]:
        f = ctx.finding(entry.fingerprint)
        fix_first.append(
            {
                "rank": entry.rank,
                "title": f.title if f is not None else entry.fingerprint,
                "rule": f.rule_id if f is not None else "–",
                "dimension": t.dimension(f.dimension) if f is not None else "–",
                "severity": f.severity.value if f is not None else "–",
                "bundled": len(entry.bundled),
                "priority": t.number(entry.priority, 2),
                "link": _permalink(f),
            }
        )
    security = ctx.security
    vulns = (
        [
            {
                "package": f"{v.package} {v.version or ''}".strip(),
                "id": v.osv_id,
                "severity": v.severity.value,
                "reach": f"{t('reach.' + v.reachability)} ({t.percent(v.reachability_confidence)})",
                "fixed": ", ".join(v.fixed_versions) or "–",
            }
            for v in sorted(security.vulnerabilities, key=lambda v: (-v.priority, v.osv_id))
        ]
        if security is not None
        else []
    )
    arch = report.architecture
    return {
        "kind": "report",
        "lang": t.locale,
        "product": meta.product_name,
        "title": t("title"),
        "subject": repo_label(report),
        "commits": [
            {"key": r.key, "name": r.name, "sha": r.commit_sha, "short": r.commit_sha[:7]} for r in meta.repos
        ],
        "commit_link": commit_link,
        "date": _date(meta.head_date, t.locale),
        "grade": report.overall.grade.value,
        "grade_class": f"grade-{report.overall.grade.value.lower()}",
        "score": t.number(report.overall.score),
        "verdict": report.overall.verdict,
        "cap_reason": report.overall.cap_reason if report.overall.capped else None,
        "summary": [s.text for s in report.management_summary.sentences],
        "dimensions": dimensions,
        "top": top,
        "map": image_data_uri(blob),
        "architecture": t(
            "architecture", style=arch.style, modules=arch.module_count, confidence=t.percent(arch.confidence)
        ),
        "drift": t("drift_summary", bad=teaser.bad, good=teaser.good, since=teaser.since_label)
        if teaser
        else None,
        "drift_rows": drift_rows,
        "plan_statement": report.plan.statement or " → ".join(report.plan.grade_path),
        "footer": {
            "tools": ", ".join(f"{k} {v}" for k, v in sorted(tools.items())) or "–",
            "data": ", ".join(f"{s.source} {_date(s.fetched_at, t.locale)}" for s in snapshots)
            or t("no_snapshots"),
            "robustness": t(
                "robustness_value",
                jaccard=t.number(robustness.top10_jaccard, 2),
                equal=t("yes") if robustness.report_hash_equal else t("no"),
            )
            if robustness is not None
            else t("robustness_none"),
            "ai": t("ai_value", calls=llm.calls, cost=t.number(llm.cost_eur, 2), provider=llm.provider or "–")
            if llm.enabled
            else t("ai_off"),
            "coverage": ", ".join(f"{c.language} ({c.tier.value})" for c in coverage.languages)
            + f" · Imports {t.percent(coverage.import_resolution_rate)}",
            "promise": method.security_promise if method is not None else t("no_code_run"),
            "stubbed": t("stubbed", count=len(coverage.stubbed_keys)) if coverage.stubbed_keys else None,
            "generated": t(
                "generated",
                product=meta.product_name,
                version=meta.pipeline_version,
                config=meta.config_hash[:12],
            ),
        },
        "fix_first": fix_first,
        "plan": plan_rows,
        "vulns": vulns,
        "security_notes": list(security.coverage_notes) if security is not None else [],
    }


def comparison_page(comparison: Comparison, t: Texts, product: str) -> dict[str, Any]:
    c = comparison
    wf = c.waterfall
    max_abs = max((abs(i.contribution) for i in wf.items), default=0.0) or 1.0
    arch = c.architecture
    arch_groups = [
        (t("arch.added"), arch.added_edges),
        (t("arch.removed"), arch.removed_edges),
        (t("arch.new_cycles"), arch.new_cycles),
        (t("arch.resolved_cycles"), arch.resolved_cycles),
        (t("arch.new_violations"), arch.new_violations),
        (t("arch.resolved_violations"), arch.resolved_violations),
    ]
    order = {"new": 0, "resolved": 1, "changed": 2, "persisting": 3}
    return {
        "kind": "comparison",
        "lang": t.locale,
        "product": product,
        "title": t("compare_title"),
        "base": {
            "short": c.base.commit_sha[:7] if c.base.commit_sha else "–",
            "date": _date(c.base.commit_date, t.locale),
            "grade": c.base.grade.value if c.base.grade else "–",
            "score": t.number(c.base.score),
        },
        "head": {
            "short": c.head.commit_sha[:7] if c.head.commit_sha else "–",
            "date": _date(c.head.commit_date, t.locale),
            "grade": c.head.grade.value if c.head.grade else "–",
            "score": t.number(c.head.score),
        },
        "compare_link": _sha_link(c.compare_url),
        "verdict": t(f"verdict.{c.verdict.kind}"),
        "verdict_kind": c.verdict.kind,
        "significance": t("significant") if c.verdict.significant else t("not_significant"),
        "reasoning": c.verdict.reasoning,
        "waterfall": [
            {
                "label": t.dimension(i.dimension),
                "value": t.number(i.contribution, 3),
                "width": round(abs(i.contribution) / max_abs * 100, 1),
                "positive": i.contribution >= 0,
            }
            for i in wf.items
        ],
        "rating": f"{t.number(wf.base_rating, 2)} → {t.number(wf.head_rating, 2)}",
        "dimensions": [
            {
                "label": t.dimension(d.metric_id),
                "base": t.number(d.base),
                "head": t.number(d.head),
                "delta": t.number(d.delta),
                "direction": None
                if d.delta is None or d.within_noise
                else ("good" if d.delta > 0 else "bad"),
            }
            for d in c.dimension_deltas
        ],
        "findings": [
            {"status": t(f"status.{f.status}"), "status_kind": f.status, "rule": f.rule_id, "title": f.title}
            for f in sorted(c.findings, key=lambda f: (order[f.status], f.rule_id, f.fingerprint))
            if f.status != "persisting"
        ][:15],
        "drift_class": arch.drift_class,
        "arch_groups": [
            {"label": label, "items": list(items[:6]), "more": max(len(items) - 6, 0)}
            for label, items in arch_groups
        ],
        "era": [
            {
                "label": s.label,
                "before": t.number(s.before, 2),
                "after": t.number(s.after, 2),
                "direction": s.direction or "–",
                "evidence": s.evidence,
            }
            for s in (c.era.signals if c.era is not None else ())
        ],
    }
