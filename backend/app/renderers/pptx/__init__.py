"""EX-01 · PowerPoint (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 27). Owned by EX-01.

Implement a ``Renderer`` (``app/contracts/plugins.py``) for pptx and list it in ``RENDERERS``. Renderers never
access the database; colours come only from ``pptx-theme.json`` (design tokens)."""

from app.contracts.plugins import Renderer

RENDERERS: tuple[Renderer, ...] = ()
