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
from app.domain.models.views import ActionsView, FindingCardData, OverviewView, SecurityView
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
    security: SecurityView | None = None
    actions: ActionsView | None = None

    def finding(self, fingerprint: str) -> Finding | None:
        return next((f for f in self.findings if f.fingerprint == fingerprint), None)


def _date(value: datetime | None) -> str:
    return "–" if value is None else value.strftime("%Y-%m-%d")


def _tools(versions: Mapping[str, str], shown: int = 6) -> str:
    """Tool versions for the one-page footer: the analysis tools first (language plugins last), then "+ N more" –
    the full list would push the rest of the footer off the page."""
    items = sorted(versions.items(), key=lambda kv: (kv[0].startswith("plugin:"), kv[0]))
    text = ", ".join(f"{k} {v}" for k, v in items[:shown])
    return f"{text} + {len(items) - shown} more" if len(items) > shown else text or "–"


def _score_class(score: float | None) -> str:
    """Colour band of a 0–100 score (same thresholds as the UI)."""
    if score is None:
        return "score-none"
    return "score-good" if score >= 70 else "score-fair" if score >= 50 else "score-poor"


def _impact(t: Texts, impact: GradeImpact | None) -> str:
    if impact is None:
        return "–"
    sign = "+" if impact.delta_score >= 0 else ""
    return f"{t.score(impact.from_score)}→{t.score(impact.to_score)} ({sign}{t.number(impact.delta_score)})"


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


def _drift(t: Texts, overview: OverviewView | None) -> str | None:
    points = [
        p for p in (overview.history.drift_score if overview is not None else ()) if p.value is not None
    ]
    if not points:
        return None
    return t("drift_value", value=t.number(points[-1].value, 0))


def report_page(report: Report, ctx: ReportContext, images: Mapping[str, bytes], t: Texts) -> dict[str, Any]:
    meta = report.meta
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
            "score": t.score(d.score),
            "width": round(d.score, 1) if d.score is not None else 0,
            "tone": _score_class(d.score).removeprefix("score-"),
            "trend": _trend(t, d.trend),
        }
        for d in report.dimensions
    ]
    actions = [
        {
            "rank": index,
            "title": a.title,
            "description": a.description,
            "findings": t("action_findings", count=len(a.finding_fingerprints)),
            "effort": a.effort.value if a.effort else "–",
        }
        for index, a in enumerate(ctx.actions.actions if ctx.actions is not None else (), start=1)
    ]
    llm = meta.llm_usage
    coverage = meta.coverage
    blob = images.get("module_graph") or next(iter(images.values()), None)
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
        "date": _date(meta.head_date),
        "score": t.score(report.overall.score),
        "score_class": _score_class(report.overall.score),
        "verdict": report.overall.verdict,
        "summary": report.summary.text,
        "dimensions": dimensions,
        "top": top,
        "map": image_data_uri(blob),
        "architecture": t(
            "architecture", style=arch.style, modules=arch.module_count, confidence=t.percent(arch.confidence)
        ),
        "drift": _drift(t, ctx.overview),
        "actions": actions,
        "footer": {
            "tools": _tools(meta.tool_versions),
            "data": ", ".join(f"{s.source} {_date(s.fetched_at)}" for s in meta.data_snapshots)
            or t("no_snapshots"),
            "ai": t("ai_value", calls=llm.calls, cost=t.number(llm.cost_eur, 2), provider=llm.provider or "–")
            if llm.enabled
            else t("ai_off"),
            "coverage": ", ".join(f"{c.language} ({c.tier.value})" for c in coverage.languages)
            + f" · Imports {t.percent(coverage.import_resolution_rate)}",
            "promise": t("no_code_run"),
            "stubbed": t("stubbed", count=len(coverage.stubbed_keys)) if coverage.stubbed_keys else None,
            "generated": t(
                "generated",
                product=meta.product_name,
                version=meta.pipeline_version,
                config=meta.config_hash[:12],
            ),
        },
        "fix_first": fix_first,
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
            "date": _date(c.base.commit_date),
            "score": t.score(c.base.score),
            "score_class": _score_class(c.base.score),
        },
        "head": {
            "short": c.head.commit_sha[:7] if c.head.commit_sha else "–",
            "date": _date(c.head.commit_date),
            "score": t.score(c.head.score),
            "score_class": _score_class(c.head.score),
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
        "rating": f"{t.score(c.base.score)} → {t.score(c.head.score)}",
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
