"""Slide building blocks: titles, text boxes, tables, native charts, pictures, speaker notes.

Every text goes through ``clip`` (cut to the box size with "…"), every colour through ``DeckTheme``.
"""

import io
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from app.renderers.pptx.texts import Texts
from app.renderers.pptx.theme import DeckTheme

EMU_PER_INCH = 914400
MARGIN = 457200
CONTENT_TOP = 1188720  # 1.3 in
TITLE_LIMIT = 90
"""Characters that fit the title placeholder on one line at the title size."""
PARAGRAPH_LIMIT = 420
"""Upper bound for any paragraph on a slide (longer texts move to the speaker notes)."""
CELL_LIMIT = 90
CODE_MAX_LINES = 16
CODE_LINE_LIMIT = 110


def clip(text: str, limit: int) -> str:
    """Cut to ``limit`` characters with an ellipsis; whitespace is collapsed."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: max(limit - 1, 1)].rstrip() + "…"


@dataclass(frozen=True)
class Run:
    text: str
    link: str | None = None
    bold: bool = False
    color: str | None = None
    """Design-token name."""


@dataclass(frozen=True)
class Para:
    runs: tuple[Run, ...]
    role: str = "body"
    level: int = 0
    mono: bool = False

    @classmethod
    def of(
        cls,
        text: str,
        role: str = "body",
        *,
        bold: bool = False,
        color: str | None = None,
        link: str | None = None,
        limit: int = PARAGRAPH_LIMIT,
        level: int = 0,
    ) -> "Para":
        return cls((Run(clip(text, limit), link=link, bold=bold, color=color),), role=role, level=level)


@dataclass(frozen=True)
class Cell:
    text: str
    link: str | None = None
    fill: str | None = None
    color: str | None = None
    bold: bool = False


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int


def inches(value: float) -> int:
    return round(value * EMU_PER_INCH)


class Deck:
    """Wraps the presentation with theme and texts and offers the building blocks used by the slide modules."""

    def __init__(self, prs: Any, theme: DeckTheme, texts: Texts) -> None:
        self.prs = prs
        self.theme = theme
        self.t = texts
        self.width = int(prs.slide_width)
        self.height = int(prs.slide_height)

    @property
    def content(self) -> Box:
        return Box(MARGIN, CONTENT_TOP, self.width - 2 * MARGIN, self.height - CONTENT_TOP - MARGIN)

    # --- slides -----------------------------------------------------------------------------------------
    def slide(self, layout: str, title: str, notes: str) -> Any:
        slide_layout = self.prs.slide_layouts.get_by_name(layout)
        if slide_layout is None:
            raise ValueError(f"template has no layout named {layout!r}")
        slide = self.prs.slides.add_slide(slide_layout)
        if slide.shapes.title is not None:
            frame = slide.shapes.title.text_frame
            frame.text = clip(title, TITLE_LIMIT)
            for paragraph in frame.paragraphs:
                self._style(paragraph, "hero" if layout == "Title" else "title", color="brand-900", bold=True)
            size = (
                self.theme.size("title") if layout != "Title" else _hero_size(self.theme.size("hero"), title)
            )
            for paragraph in frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = self._pt(size)
        slide.notes_slide.notes_text_frame.text = notes.strip()
        return slide

    @staticmethod
    def finish(slide: Any) -> None:
        """Remove placeholders that stayed empty (acceptance: no empty placeholders)."""
        for shape in list(slide.placeholders):
            if not shape.has_text_frame or not shape.text_frame.text.strip():
                shape._element.getparent().remove(shape._element)

    def fill_placeholder(self, slide: Any, idx: int, paragraphs: Sequence[Para]) -> None:
        for shape in slide.placeholders:
            if shape.placeholder_format.idx == idx:
                self._write(shape.text_frame, paragraphs)
                return

    # --- text -------------------------------------------------------------------------------------------
    def text(
        self,
        slide: Any,
        box: Box,
        paragraphs: Sequence[Para],
        *,
        fill: str | None = None,
        anchor_middle: bool = False,
    ) -> None:

        shape = slide.shapes.add_textbox(box.x, box.y, box.w, box.h)
        frame = shape.text_frame
        frame.word_wrap = True
        if anchor_middle:
            frame.vertical_anchor = import_module("pptx.enum.text").MSO_ANCHOR.MIDDLE
        if fill is not None:
            self._fill(shape.fill, fill)
        self._write(frame, paragraphs)

    def code(
        self, slide: Any, box: Box, content: str, first_line: int, focus_line: int | None = None
    ) -> None:
        """Code excerpt as a monospace text box with line numbers (no image: stays editable/searchable).
        At most ``CODE_MAX_LINES`` lines, windowed so that ``focus_line`` (the finding's span) is visible."""
        all_lines = content.rstrip("\n").split("\n")
        offset = 0
        if focus_line is not None and len(all_lines) > CODE_MAX_LINES:
            offset = min(max(focus_line - first_line - 3, 0), len(all_lines) - CODE_MAX_LINES)
        lines = all_lines[offset : offset + CODE_MAX_LINES]
        first_line += offset
        width = len(str(first_line + len(lines)))
        paragraphs = [
            Para(
                (
                    Run(f"{first_line + i:>{width}}  ", color="code-line"),
                    Run(clip(line.replace("\t", "    "), CODE_LINE_LIMIT) or " ", color="code-fg"),
                ),
                role="code",
                mono=True,
            )
            for i, line in enumerate(lines)
        ]
        self.text(slide, box, paragraphs, fill="code-bg")

    def _write(self, frame: Any, paragraphs: Sequence[Para]) -> None:
        frame.word_wrap = True
        for index, para in enumerate(paragraphs):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.level = para.level
            for spec in para.runs:
                run = paragraph.add_run()
                run.text = spec.text
                font = run.font
                font.size = self._pt(self.theme.size(para.role))
                font.bold = spec.bold
                name = self.theme.font_mono if para.mono else self.theme.font_sans
                if name:
                    font.name = name
                color = spec.color or ("link" if spec.link else None)
                if color and self.theme.hex(color):
                    font.color.rgb = import_module("pptx.dml.color").RGBColor.from_string(
                        self.theme.hex(color)
                    )
                if spec.link:
                    run.hyperlink.address = spec.link

    def _style(self, paragraph: Any, role: str, *, color: str | None, bold: bool) -> None:

        for run in paragraph.runs:
            run.font.size = self._pt(self.theme.size(role))
            run.font.bold = bold
            if self.theme.font_sans:
                run.font.name = self.theme.font_sans
            hex_value = self.theme.hex(color) if color else None
            if hex_value:
                run.font.color.rgb = import_module("pptx.dml.color").RGBColor.from_string(hex_value)

    # --- tables -----------------------------------------------------------------------------------------
    def table(
        self,
        slide: Any,
        box: Box,
        header: Sequence[str],
        rows: Sequence[Sequence[Cell]],
        widths: Sequence[float] | None = None,
        *,
        role: str = "small",
    ) -> None:

        shape = slide.shapes.add_table(len(rows) + 1, len(header), box.x, box.y, box.w, box.h)
        table = shape.table
        if widths is not None:
            total = sum(widths)
            for index, weight in enumerate(widths):
                table.columns[index].width = import_module("pptx.util").Emu(round(box.w * weight / total))
        row_height = import_module("pptx.util").Emu(min(box.h // (len(rows) + 1), inches(0.45)))
        for row in table.rows:
            row.height = row_height
        for col, label in enumerate(header):
            self._cell(
                table.cell(0, col),
                Cell(label, fill="surface-subtle", color="text-secondary", bold=True),
                role,
            )
        for r, cells in enumerate(rows, start=1):
            for col, cell in enumerate(cells):
                fill = cell.fill or ("surface-subtle" if r % 2 == 0 else "surface")
                self._cell(table.cell(r, col), Cell(cell.text, cell.link, fill, cell.color, cell.bold), role)

    def _cell(self, target: Any, cell: Cell, role: str) -> None:
        if cell.fill and self.theme.hex(cell.fill):
            self._fill(target.fill, cell.fill)
        frame = target.text_frame
        frame.text = ""
        self._write(
            frame, [Para((Run(clip(cell.text, CELL_LIMIT) or "–", cell.link, cell.bold, cell.color),), role)]
        )

    # --- charts -----------------------------------------------------------------------------------------
    def line_chart(
        self,
        slide: Any,
        box: Box,
        categories: Sequence[str],
        series: Sequence[tuple[str, Sequence[float | None], str]],
        *,
        number_format: str = "0.0",
        smooth: bool = False,
    ) -> None:

        data = import_module("pptx.chart.data").CategoryChartData(number_format=number_format)
        data.categories = list(categories)
        for name, values, _ in series:
            data.add_series(name, list(values))
        chart = slide.shapes.add_chart(
            import_module("pptx.enum.chart").XL_CHART_TYPE.LINE_MARKERS, box.x, box.y, box.w, box.h, data
        ).chart
        chart.has_legend = len(series) > 1
        if chart.has_legend:
            chart.legend.position = import_module("pptx.enum.chart").XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        for plot_series, (_, _, token) in zip(chart.plots[0].series, series, strict=True):
            plot_series.smooth = smooth
            self._line(plot_series.format.line, token)
            plot_series.marker.format.fill.solid()
            self._color(plot_series.marker.format.fill.fore_color, token)
        self._axes(chart)

    def bar_chart(
        self,
        slide: Any,
        box: Box,
        categories: Sequence[str],
        series: Sequence[tuple[str, Sequence[float | None], str | None]],
        *,
        horizontal: bool = False,
        stacked: bool = False,
        number_format: str = "0.00",
        labels: bool = True,
    ) -> None:
        """Native bar chart. A series with token ``None`` is invisible (waterfall base series)."""

        kinds = {
            (False, False): import_module("pptx.enum.chart").XL_CHART_TYPE.COLUMN_CLUSTERED,
            (False, True): import_module("pptx.enum.chart").XL_CHART_TYPE.COLUMN_STACKED,
            (True, False): import_module("pptx.enum.chart").XL_CHART_TYPE.BAR_CLUSTERED,
            (True, True): import_module("pptx.enum.chart").XL_CHART_TYPE.BAR_STACKED,
        }
        data = import_module("pptx.chart.data").CategoryChartData(number_format=number_format)
        data.categories = list(categories)
        for name, values, _ in series:
            data.add_series(name, list(values))
        chart = slide.shapes.add_chart(kinds[(horizontal, stacked)], box.x, box.y, box.w, box.h, data).chart
        visible = [s for s in series if s[2] is not None]
        chart.has_legend = len(visible) > 1
        if chart.has_legend:
            chart.legend.position = import_module("pptx.enum.chart").XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        plot = chart.plots[0]
        plot.gap_width = 60
        if stacked:
            plot.overlap = 100
        for plot_series, (_, _, token) in zip(plot.series, series, strict=True):
            plot_series.invert_if_negative = False
            if token is None:
                plot_series.format.fill.background()
                plot_series.format.line.fill.background()
                continue
            plot_series.format.fill.solid()
            self._color(plot_series.format.fill.fore_color, token)
            if labels:
                plot_series.data_labels.show_value = True
                plot_series.data_labels.number_format = number_format
                plot_series.data_labels.number_format_is_linked = False
                plot_series.data_labels.font.size = self._pt(self.theme.size("caption"))
        if horizontal:
            chart.category_axis.reverse_order = True
        self._axes(chart)

    def xy_chart(
        self,
        slide: Any,
        box: Box,
        series: Sequence[tuple[str, Sequence[tuple[float, float]], str]],
    ) -> None:

        data = import_module("pptx.chart.data").XyChartData()
        for name, points, _ in series:
            target = data.add_series(name)
            for x, y in points:
                target.add_data_point(x, y)
        chart = slide.shapes.add_chart(
            import_module("pptx.enum.chart").XL_CHART_TYPE.XY_SCATTER_LINES_NO_MARKERS,
            box.x,
            box.y,
            box.w,
            box.h,
            data,
        )
        chart = chart.chart
        chart.has_legend = True
        chart.legend.position = import_module("pptx.enum.chart").XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        for plot_series, (_, _, token) in zip(chart.plots[0].series, series, strict=True):
            self._line(plot_series.format.line, token)
        self._axes(chart)

    def _axes(self, chart: Any) -> None:
        size = self._pt(self.theme.size("caption"))
        chart.font.size = size
        if self.theme.font_sans:
            chart.font.name = self.theme.font_sans
        try:
            value_axis = chart.value_axis
        except ValueError:  # pragma: no cover - every chart type used here has a value axis
            return
        value_axis.has_major_gridlines = True
        self._line(value_axis.major_gridlines.format.line, "chart-grid")
        self._line(value_axis.format.line, "chart-axis")

    # --- pictures ---------------------------------------------------------------------------------------
    def picture(self, slide: Any, box: Box, blob: bytes) -> bool:
        """Fit an image into ``box`` keeping its aspect ratio. ``False`` if the bytes are not an image."""

        try:
            width_px, height_px = import_module("pptx.parts.image").Image.from_blob(blob).size
        except Exception:
            return False
        if width_px <= 0 or height_px <= 0:
            return False
        scale = min(box.w / width_px, box.h / height_px)
        width, height = round(width_px * scale), round(height_px * scale)
        x = box.x + (box.w - width) // 2
        y = box.y + (box.h - height) // 2
        slide.shapes.add_picture(io.BytesIO(blob), x, y, width, height)
        return True

    # --- primitives ---------------------------------------------------------------------------------------
    def card(self, slide: Any, box: Box, fill: str) -> None:

        shape = slide.shapes.add_shape(
            import_module("pptx.enum.shapes").MSO_SHAPE.ROUNDED_RECTANGLE, box.x, box.y, box.w, box.h
        )
        shape.adjustments[0] = 0.08
        self._fill(shape.fill, fill)
        shape.line.fill.background()
        shape.shadow.inherit = False

    def _fill(self, fill: Any, token: str) -> None:
        if self.theme.hex(token) is None:
            return
        fill.solid()
        self._color(fill.fore_color, token)

    def _line(self, line: Any, token: str) -> None:
        hex_value = self.theme.hex(token)
        if hex_value is None:
            return

        line.color.rgb = import_module("pptx.dml.color").RGBColor.from_string(hex_value)

    def _color(self, color: Any, token: str) -> None:
        hex_value = self.theme.hex(token)
        if hex_value is None:
            return

        color.rgb = import_module("pptx.dml.color").RGBColor.from_string(hex_value)

    @staticmethod
    def _pt(value: float) -> Any:

        return import_module("pptx.util").Pt(value)


def _hero_size(hero: float, title: str) -> float:
    """Title-slide size: the full hero size for short names, scaled down for long ones (e.g. ``owner/repository``)
    so the name stays on one or two lines and never runs into the subtitle; at least 40 pt."""
    length = len(title.strip())
    return hero if length <= 18 else max(40.0, round(hero * 18 / length, 1))
