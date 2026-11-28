"""EX-03 acceptance: fixture report → self-contained HTML (and the same HTML as one-page PDF), Markdown; all
links pin the commit SHA; no hard-coded colours."""

import json
import re
from pathlib import Path

import pytest

from app.contracts.artifacts import Key
from app.contracts.plugins import RenderAssets
from app.domain.models.findings import FindingList, RankedFingerprints
from app.domain.models.report import Report
from app.domain.models.views import MethodologyView, OverviewView, SecurityView, TimelineView
from app.renderers.report import (
    HtmlReportRenderer,
    MarkdownReportRenderer,
    PdfReportRenderer,
    RendererUnavailable,
    ReportContext,
)
from app.renderers.report.renderer import summary_page_count
from tests.support import BACKEND_DIR, FIXTURE_ARTIFACTS, load_fixture_artifacts

FIXTURE = "layered-java"
SHA = "a8a0c37e9f7ea81af54e47aec1ce469b35bc214d"
HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{3,8}\b|rgba?\(")


def _inputs() -> tuple[Report, ReportContext, RenderAssets]:
    keys = [Key.REPORT, Key.FINDINGS_ALL, Key.REPORT_TOP_FINDINGS, Key.VIEW_OVERVIEW, Key.VIEW_TIMELINE]
    keys += [Key.VIEW_SECURITY, Key.VIEW_METHODOLOGY]
    a = load_fixture_artifacts(FIXTURE, keys)
    report, findings, ranked = a[Key.REPORT], a[Key.FINDINGS_ALL], a[Key.REPORT_TOP_FINDINGS]
    assert isinstance(report, Report) and isinstance(findings, FindingList)
    assert isinstance(ranked, RankedFingerprints)
    overview, timeline = a[Key.VIEW_OVERVIEW], a[Key.VIEW_TIMELINE]
    security, method = a[Key.VIEW_SECURITY], a[Key.VIEW_METHODOLOGY]
    assert isinstance(overview, OverviewView) and isinstance(timeline, TimelineView)
    assert isinstance(security, SecurityView) and isinstance(method, MethodologyView)
    context = ReportContext(findings.findings, ranked, overview, timeline, security, method)
    tokens = json.loads(
        (BACKEND_DIR.parent / "packages" / "design-tokens" / "tokens.json").read_text("utf-8")
    )
    theme = {
        "colors": {k: v[:7].upper() for k, v in tokens["color"]["light"].items()},
        "fonts": {"sans": "Inter"},
    }
    image = (FIXTURE_ARTIFACTS / FIXTURE / "view.images.module_graph.bin").read_bytes()
    return report, context, RenderAssets(theme=theme, images={"module_graph": image})


def test_fixture_report_renders_html_markdown_and_one_page_pdf(tmp_path: Path) -> None:
    report, context, assets = _inputs()

    html = HtmlReportRenderer(context).render(report, assets, tmp_path / "html").path.read_text("utf-8")
    assert report.overall.verdict in html and "Zuerst beheben" in html and "Anhang" in html
    assert 'src="data:image/png;base64,' in html  # self-contained: embedded mini module map
    assert not re.search(r'(src|href)="(?!data:|https://)', html)  # no external/relative resources
    links = re.findall(r'href="([^"]+)"', html)
    assert len(links) >= 5 and all(SHA in link for link in links)
    style = re.search(r"<style>(.*?)</style>", html, re.DOTALL)
    assert style is not None
    tokens_block, _, rules = style.group(1).partition("}")  # first block = generated :root custom properties
    assert ":root" in tokens_block and "--grade-c:" in tokens_block
    assert not HEX_COLOR.search(rules) and not HEX_COLOR.search(
        re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    )

    markdown = MarkdownReportRenderer(context).render(report, assets, tmp_path / "md").path.read_text("utf-8")
    md_links = re.findall(r"\]\((https?://[^)]+)\)", markdown)
    assert md_links and all(SHA in link for link in md_links)
    assert "| 1 | [Module hängen im Kreis voneinander ab]" in markdown
    # deterministic
    assert HtmlReportRenderer(context).render(report, assets, tmp_path / "h2").path.read_text("utf-8") == html

    try:
        pages = summary_page_count(report, assets, context)
    except RendererUnavailable:
        with pytest.raises(RendererUnavailable):  # graceful: clear error, handler → export "unavailable"
            PdfReportRenderer(context).render(report, assets, tmp_path / "pdf")
        return
    assert pages == 1  # the summary is exactly one A4 page
    pdf = PdfReportRenderer(context).render(report, assets, tmp_path / "pdf")
    assert pdf.path.read_bytes().startswith(b"%PDF")
