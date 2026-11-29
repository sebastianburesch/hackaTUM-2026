"""EX-01 acceptance: render the fixture report, reopen with python-pptx – slide count, no empty placeholders,
links present, no text over the limit, native charts, deterministic bytes."""

import json
from pathlib import Path

import pytest

from app.contracts.artifacts import Key
from app.contracts.plugins import RenderAssets
from app.domain.models.findings import FindingList, SnippetSet
from app.domain.models.report import Report
from app.domain.models.views import (
    ActionsView,
    HotspotsView,
    OverviewView,
    SecurityView,
)
from app.renderers.pptx import DeckContext, PptxRenderer
from app.renderers.pptx.kit import PARAGRAPH_LIMIT, TITLE_LIMIT
from tests.support import BACKEND_DIR, FIXTURE_ARTIFACTS, load_fixture_artifacts

pptx = pytest.importorskip("pptx")

FIXTURE = "layered-java"


def _theme() -> dict[str, object]:
    """Same mapping as packages/design-tokens/build.mjs writes to dist/pptx-theme.json."""
    tokens = json.loads(
        (BACKEND_DIR.parent / "packages" / "design-tokens" / "tokens.json").read_text("utf-8")
    )
    return {
        "colors": {k: v[:7].upper() for k, v in tokens["color"]["light"].items()},
        "fonts": {"sans": "Inter", "mono": "Consolas"},
        "sizes": {k: float(t["size"].removesuffix("rem")) * 16 for k, t in tokens["font"]["text"].items()},
    }


def _render(out: Path) -> Path:
    keys = [
        Key.REPORT,
        Key.FINDINGS_ALL,
        Key.FINDINGS_SNIPPETS,
        Key.VIEW_OVERVIEW,
        Key.VIEW_HOTSPOTS,
        Key.VIEW_SECURITY,
        Key.VIEW_ACTIONS,
    ]
    a = load_fixture_artifacts(FIXTURE, keys)
    assert isinstance(a[Key.REPORT], Report) and isinstance(a[Key.FINDINGS_ALL], FindingList)
    assert isinstance(a[Key.FINDINGS_SNIPPETS], SnippetSet)
    context = DeckContext(
        findings=a[Key.FINDINGS_ALL].findings,
        snippets=a[Key.FINDINGS_SNIPPETS].snippets,
        overview=a[Key.VIEW_OVERVIEW] if isinstance(a[Key.VIEW_OVERVIEW], OverviewView) else None,
        hotspots=a[Key.VIEW_HOTSPOTS] if isinstance(a[Key.VIEW_HOTSPOTS], HotspotsView) else None,
        security=a[Key.VIEW_SECURITY] if isinstance(a[Key.VIEW_SECURITY], SecurityView) else None,
        actions=a[Key.VIEW_ACTIONS] if isinstance(a[Key.VIEW_ACTIONS], ActionsView) else None,
    )
    image = (FIXTURE_ARTIFACTS / FIXTURE / "view.images.module_graph.bin").read_bytes()
    assets = RenderAssets(theme=_theme(), images={"module_graph": image})
    result = PptxRenderer(context).render(a[Key.REPORT], assets, out)
    assert result.size_bytes == result.path.stat().st_size
    return result.path


def test_fixture_report_renders_a_complete_editable_deck(tmp_path: Path) -> None:
    first = _render(tmp_path / "a")
    deck = pptx.Presentation(str(first))

    assert len(deck.slides) == 14  # pyramid structure incl. three finding-detail slides
    links: list[str] = []
    charts = 0
    for slide in deck.slides:
        assert slide.slide_layout.name in {
            "Title",
            "Section",
            "Overview",
            "Findings",
            "FindingDetail",
            "Chart",
            "Image",
            "Comparison",
            "Appendix",
        }
        for placeholder in slide.placeholders:
            assert placeholder.text_frame.text.strip(), f"empty placeholder on {slide.slide_layout.name}"
        assert len(slide.shapes.title.text_frame.text) <= TITLE_LIMIT
        assert slide.notes_slide.notes_text_frame.text.strip(), "speaker notes missing"
        frames = [s.text_frame for s in slide.shapes if s.has_text_frame]
        frames += [
            c.text_frame for s in slide.shapes if s.has_table for row in s.table.rows for c in row.cells
        ]
        for frame in frames:
            for paragraph in frame.paragraphs:
                assert len(paragraph.text) <= PARAGRAPH_LIMIT
                links += [r.hyperlink.address for r in paragraph.runs if r.hyperlink.address]
        charts += sum(1 for s in slide.shapes if s.has_chart)

    assert links and all("/blob/a8a0c37e9f7ea81af54e47aec1ce469b35bc214d/" in url for url in links)
    assert charts >= 1  # native charts (hotspots; score timeline when history exists)
    # Same input → byte-identical deck (Abschnitt 2.2).
    assert _render(tmp_path / "b").read_bytes() == first.read_bytes()


