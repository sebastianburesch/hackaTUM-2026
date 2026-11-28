"""EX-02 · SARIF (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 27). Owned by EX-02.

Implement a ``Renderer`` (``app/contracts/plugins.py``) for sarif and list it in ``RENDERERS``. Renderers never
access the database; colours come only from ``pptx-theme.json`` (design tokens)."""

from app.contracts.plugins import Renderer

RENDERERS: tuple[Renderer, ...] = ()
