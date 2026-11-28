"""EX-03 · Qualitätsbericht (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 27). Owned by EX-03.

One-page quality report (A4 landscape) plus optional appendix as self-contained HTML, PDF (WeasyPrint from the
same HTML) and Markdown. Renderers never access the database; colours come only from ``pptx-theme.json``."""

from app.contracts.plugins import Renderer
from app.renderers.report.page import ReportContext
from app.renderers.report.renderer import (
    HtmlReportRenderer,
    MarkdownReportRenderer,
    PdfReportRenderer,
    RendererUnavailable,
)

RENDERERS: tuple[Renderer, ...] = (HtmlReportRenderer(), PdfReportRenderer(), MarkdownReportRenderer())

__all__ = [
    "RENDERERS",
    "HtmlReportRenderer",
    "MarkdownReportRenderer",
    "PdfReportRenderer",
    "RendererUnavailable",
    "ReportContext",
]
