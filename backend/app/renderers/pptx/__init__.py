"""EX-01 · PowerPoint (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 27). Owned by EX-01.

``PptxRenderer`` turns a ``Report`` (15-slide pyramid deck) or a ``Comparison`` (comparison deck) into a
natively editable PPTX. Layouts are looked up by name in ``template.pptx`` (``make pptx-template``); colours come
only from ``pptx-theme.json``. python-pptx is imported lazily (worker image only, ``analysis`` extra)."""

from app.contracts.plugins import Renderer
from app.renderers.pptx.context import DeckContext
from app.renderers.pptx.renderer import PptxRenderer

RENDERERS: tuple[Renderer, ...] = (PptxRenderer(),)

__all__ = ["RENDERERS", "DeckContext", "PptxRenderer"]
