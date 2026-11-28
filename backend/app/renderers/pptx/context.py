"""Supplementary inputs of the deck besides ``Report``/``Comparison`` and ``RenderAssets``.

The backbone export flow passes only the report, the theme and the images. The deck additionally needs the
view models BE-24 produces (finding details, hotspots, timeline, plan, security, methodology). The worker handler
``export_pptx`` reads them from the analysis' artefacts and hands them over here; the renderer itself never
touches the database (Abschnitt 13.7). Every field is optional – missing inputs give an honest "not available"
slide instead of an error.
"""

from dataclasses import dataclass

from app.domain.models.analysis import SurvivalCurves
from app.domain.models.findings import Finding, Snippet
from app.domain.models.timeline import TimelineSeriesSet
from app.domain.models.views import (
    ArchitectureInsightsView,
    HotspotsView,
    MethodologyView,
    OverviewView,
    SecurityView,
    TimelineView,
)


@dataclass(frozen=True)
class DeckContext:
    findings: tuple[Finding, ...] = ()
    snippets: tuple[Snippet, ...] = ()
    overview: OverviewView | None = None
    hotspots: HotspotsView | None = None
    timeline: TimelineView | None = None
    series: TimelineSeriesSet | None = None
    """``timeline.series`` (events carry the exact cutoff date for the score chart)."""
    security: SecurityView | None = None
    methodology: MethodologyView | None = None
    architecture: ArchitectureInsightsView | None = None
    survival: SurvivalCurves | None = None
    """Comparison deck only: survival curves of the head analysis (KI-Ära slide)."""

    def finding(self, fingerprint: str) -> Finding | None:
        return next((f for f in self.findings if f.fingerprint == fingerprint), None)

    def snippet_for(self, finding: Finding) -> Snippet | None:
        """Stored excerpt that best covers the finding's primary span (largest overlap, then path order)."""
        spans = [finding.primary_span] if finding.primary_span is not None else list(finding.all_spans)
        best: tuple[int, int, Snippet] | None = None
        for index, snippet in enumerate(self.snippets):
            for span in spans:
                if span is None or span.path != snippet.path or span.repo != snippet.repo:
                    continue
                overlap = min(span.end_line, snippet.end_line) - max(span.start_line, snippet.start_line) + 1
                if overlap <= 0:
                    continue
                candidate = (overlap, -index, snippet)
                if best is None or candidate[:2] > best[:2]:
                    best = candidate
        return best[2] if best is not None else None
