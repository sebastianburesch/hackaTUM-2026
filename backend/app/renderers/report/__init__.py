"""EX-03 · Qualitätsbericht (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 27). Owned by EX-03.

Implement a ``Renderer`` (``app/contracts/plugins.py``) for report_html, report_pdf, report_md and list it in ``RENDERERS``. Renderers never
access the database; colours come only from ``pptx-theme.json`` (design tokens)."""

from app.contracts.plugins import Renderer

RENDERERS: tuple[Renderer, ...] = ()
