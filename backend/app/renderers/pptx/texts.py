"""Slide texts (English). Kept in the module: renderers do not read the rule templates (no pipeline access)."""

from app.domain.models.common import Dimension

_TEXTS: dict[str, str] = {
    "deck.title": "Quality analysis",
    "deck.compare_title": "Comparison of two commits",
    "commit": "Commit",
    "date": "Data as of",
    "score": "Overall score",
    "exec.title": "Executive summary: overall score {score} of 100",
    "kpi.title": "Key figures: six areas",
    "kpi.dimension": "Area",
    "kpi.score": "Score",
    "kpi.trend": "Trend",
    "kpi.confidence": "Confidence",
    "kpi.not_iso": "not ISO/IEC 25010",
    "trend.none": "–",
    "trend.noise": "within noise",
    "timeline.title": "Overall score over time",
    "timeline.before": "before cutoff",
    "timeline.after": "after cutoff",
    "timeline.series": "Overall score",
    "timeline.cutoff": "Cutoff: {label}",
    "timeline.empty": "No time series available – too few snapshots.",
    "fix.title": "Fix first: the five most important findings",
    "fix.rank": "#",
    "fix.finding": "Finding",
    "fix.dimension": "Area",
    "fix.impact": "Expected impact",
    "fix.effort": "Effort",
    "fix.link": "Code",
    "fix.empty": "No findings – nothing to fix first.",
    "finding.facts": "Facts",
    "finding.fix": "Fix",
    "finding.code": "Evidence",
    "finding.link": "Open in code (permalink with SHA)",
    "finding.no_fix": "No automatic fix suggestion; see the reasoning in the notes.",
    "finding.no_snippet": "No stored code excerpt.",
    "finding.candidate": "Candidate",
    "arch.title": "Architecture: {style} ({confidence} confidence)",
    "arch.modules": "Modules",
    "arch.layers": "Layers",
    "arch.alternatives": "Alternatives",
    "arch.no_image": "No module graph image available.",
    "hot.title": "Change hotspots: the most frequently changed files",
    "hot.series": "Changes",
    "hot.empty": "No change hotspots – not enough history.",
    "drift.title": "Drift score over time",
    "drift.series": "Drift score",
    "drift.explain": "Share of the tracked metrics that are worse than their baseline band (0 = no drift).",
    "drift.empty": "No drift data available.",
    "actions.title": "Top actions",
    "actions.action": "Action",
    "actions.findings": "Findings",
    "actions.effort": "Effort",
    "actions.empty": "No actions needed.",
    "sec.title": "Vulnerabilities: known vulnerabilities and reachability",
    "sec.package": "Package",
    "sec.id": "ID",
    "sec.severity": "Severity",
    "sec.reach": "Reachability",
    "sec.fix": "Fixed in",
    "sec.empty": "No known vulnerabilities found in the dependencies.",
    "sec.other": "Secrets: {secrets} · Code patterns: {sast} · Configuration: {config}",
    "reach.declared": "declared",
    "reach.imported": "imported",
    "reach.symbol_reached": "symbol reached",
    "trust.title": "Why you can trust these numbers",
    "trust.aspect": "Aspect",
    "trust.value": "Status",
    "trust.tools": "Tool versions",
    "trust.data": "Data snapshots",
    "trust.determinism": "Determinism",
    "trust.determinism_value": "configuration {config}, pipeline {pipeline}: same commit and configuration give the same result",
    "trust.llm": "AI cost",
    "trust.llm_value": "{calls} calls, €{cost} ({provider})",
    "trust.llm_off": "AI disabled – all texts from text templates",
    "trust.coverage": "Coverage",
    "trust.coverage_value": "{languages}; import resolution {rate}",
    "trust.no_snapshots": "no external data queried",
    "trust.promise": "No code of the analysed repository was executed.",
    "trust.stubbed": "WARNING: development mode – {count} artefacts come from fixtures.",
    "cmp.verdict": "Verdict: {kind}",
    "cmp.significant": "statistically significant",
    "cmp.not_significant": "not significant",
    "cmp.waterfall": "Waterfall: contribution per area (score points)",
    "cmp.base": "Base",
    "cmp.head": "Result",
    "cmp.up": "Improvement",
    "cmp.down": "Deterioration",
    "cmp.dims": "Area deltas",
    "cmp.metric": "Area",
    "cmp.value": "Score",
    "cmp.delta": "Δ",
    "cmp.before": "before",
    "cmp.after": "after",
    "cmp.arch": "Architecture diff: {drift_class}",
    "cmp.arch.added": "new edges",
    "cmp.arch.removed": "removed edges",
    "cmp.arch.new_cycles": "new cycles",
    "cmp.arch.resolved_cycles": "resolved cycles",
    "cmp.arch.new_violations": "new violations",
    "cmp.arch.resolved_violations": "resolved violations",
    "cmp.findings": "New and resolved findings",
    "cmp.status": "Status",
    "cmp.rule": "Rule",
    "cmp.title_col": "Finding",
    "cmp.findings_empty": "No changes in findings.",
    "cmp.era": "AI-era indicators (indications, not proof)",
    "cmp.era_signal": "Indication",
    "cmp.era_empty": "No AI-era evaluation for this comparison.",
    "cmp.survival": "Survival curves of new code lines",
    "cmp.method": "Comparison method",
    "status.new": "new",
    "status.resolved": "resolved",
    "status.persisting": "persisting",
    "status.changed": "changed",
    "verdict.improved": "improved",
    "verdict.worsened": "worsened",
    "verdict.mixed": "mixed",
    "verdict.unchanged": "unchanged",
    "notes.sources": "Sources",
}

_DIMENSIONS: dict[Dimension, str] = {
    Dimension.MODULARITY: "Modularity",
    Dimension.ANALYSABILITY: "Analysability",
    Dimension.MODIFIABILITY: "Modifiability",
    Dimension.TESTABILITY: "Testability",
    Dimension.SECURITY: "Security",
    Dimension.KNOWLEDGE: "Knowledge distribution",
}


class Texts:
    locale = "en"

    def __call__(self, key: str, **values: object) -> str:
        template = _TEXTS.get(key, key)
        return template.format(**values) if values else template

    def dimension(self, dimension: Dimension | str) -> str:
        try:
            return _DIMENSIONS[Dimension(dimension)]
        except ValueError:
            return str(dimension)

    def number(self, value: float | None, digits: int = 1) -> str:
        """``None`` is shown as "–" (never 0, Abschnitt 2.5)."""
        if value is None:
            return "–"
        return f"{value:.{digits}f}"

    def percent(self, value: float | None) -> str:
        return "–" if value is None else f"{self.number(value * 100, 0)}%"

    def score(self, value: float | None) -> str:
        """Score on the 1–100 scale (rounded half up, never below 1)."""
        if value is None:
            return "–"
        return str(max(1, min(100, int(value + 0.5))))
