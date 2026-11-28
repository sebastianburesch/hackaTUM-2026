"""Repo/system deck in pyramid order (Steckbrief EX-01, slides 1–15) [POC: ``slides.py``]."""

import posixpath
from collections.abc import Mapping, Sequence
from datetime import datetime

from app.domain.models.findings import Finding
from app.domain.models.report import Report
from app.domain.models.scores import GradeImpact, Trend
from app.domain.models.views import FindingCardData
from app.renderers.pptx.context import DeckContext
from app.renderers.pptx.kit import Box, Cell, Deck, Para, Run, clip, inches

TOP_N = 5
DETAIL_N = 3
HOTSPOT_N = 10


def repo_label(report: Report) -> str:
    repos = report.meta.repos
    if report.meta.kind == "system" or len(repos) > 1:
        return "System: " + ", ".join(r.name for r in repos)
    repo = repos[0] if repos else None
    return f"{repo.owner}/{repo.name}" if repo and repo.owner else (repo.name if repo else "Repository")


def format_date(value: datetime, locale: str) -> str:
    return value.strftime("%Y-%m-%d") if locale == "en" else value.strftime("%d.%m.%Y")


def impact_text(deck: Deck, impact: GradeImpact | None) -> str:
    if impact is None:
        return "–"
    delta = deck.t.number(impact.delta_score)
    sign = "+" if impact.delta_score >= 0 else ""
    return f"{impact.from_grade}→{impact.to_grade} ({sign}{delta})"


def overall_impact(impacts: Sequence[GradeImpact]) -> GradeImpact | None:
    return next((i for i in impacts if i.dimension == "overall"), impacts[0] if impacts else None)


def trend_text(deck: Deck, trend: Trend) -> str:
    if trend.delta_score is None:
        return deck.t("trend.none")
    if trend.within_noise or trend.direction in (None, "flat"):
        return f"{deck.t('trend.noise')} ({deck.t.number(trend.delta_score)})"
    arrow = "▲" if trend.direction == "up" else "▼"
    return f"{arrow} {deck.t.number(trend.delta_score)}"


class RepoDeck:
    def __init__(self, deck: Deck, report: Report, context: DeckContext, images: Mapping[str, bytes]) -> None:
        self.d = deck
        self.t = deck.t
        self.r = report
        self.c = context
        self.images = images
        self.cards = self._cards()

    # --- data helpers ----------------------------------------------------------------------------------
    def _cards(self) -> tuple[FindingCardData, ...]:
        if self.c.overview is not None and self.c.overview.top_findings:
            return self.c.overview.top_findings[:TOP_N]
        cards: list[FindingCardData] = []
        for rank, fingerprint in enumerate(self.r.top_findings[:TOP_N], start=1):
            finding = self.c.finding(fingerprint)
            if finding is None:
                continue
            cards.append(
                FindingCardData(
                    fingerprint=finding.fingerprint,
                    rank=rank,
                    rule_id=finding.rule_id,
                    title=finding.title,
                    summary=finding.summary,
                    dimension=finding.dimension,
                    severity=finding.severity,
                    is_candidate=finding.is_candidate,
                    impact=overall_impact(finding.impact),
                    effort=finding.effort,
                    primary_span=finding.primary_span,
                )
            )
        return tuple(cards)

    def _link(self, fingerprint: str) -> str | None:
        finding = self.c.finding(fingerprint)
        if finding is None:
            return None
        if finding.links.primary:
            return finding.links.primary
        return next((s.url for s in finding.links.spans if s.url), None)

    @property
    def commit(self) -> str:
        repos = self.r.meta.repos
        return ", ".join(r.commit_sha[:7] for r in repos) if repos else "–"

    @property
    def date(self) -> str:
        return format_date(self.r.meta.head_date, self.t.locale)

    def _sources(self, *items: str) -> str:
        lines = [line for line in items if line]
        return f"\n\n{self.t('notes.sources')}: " + "; ".join(lines) if lines else ""

    # --- build ------------------------------------------------------------------------------------------
    def build(self) -> None:
        self.title()
        self.executive()
        self.kpis()
        self.timeline()
        self.fix_first()
        for card in self.cards[:DETAIL_N]:
            self.finding_detail(card)
        self.architecture()
        self.hotspots()
        self.drift()
        self.plan()
        self.security()
        self.trust()
        self.next_steps()

    def title(self) -> None:
        overall = self.r.overall
        slide = self.d.slide(
            "Title",
            repo_label(self.r),
            f"{self.r.meta.product_name}: {self.t('deck.title')} {repo_label(self.r)}. "
            f"{self.t('commit')} {self.commit}, {self.t('date')} {self.date}. {overall.verdict}",
        )
        subtitle = (
            f"{self.t('deck.title')} · {self.t('commit')} {self.commit} · {self.t('date')} {self.date} · "
            f"{self.t('grade')} {overall.grade}"
        )
        self.d.fill_placeholder(slide, 1, [Para.of(subtitle, "subtitle", color="text-secondary")])
        self.d.finish(slide)

    def executive(self) -> None:
        overall = self.r.overall
        sentences = self.r.management_summary.sentences
        notes = (
            f"{overall.verdict}\n"
            + "\n".join(
                f"- {s.text} (Belege: {', '.join(f'{r.kind}:{r.id}' for r in s.refs)})" for s in sentences
            )
            + (f"\nDeckelung: {overall.cap_reason}" if overall.capped and overall.cap_reason else "")
            + self._sources("Bewertungsmodell BE-21 (Abschnitt 11.5)", "Textbausteine BE-24")
        )
        slide = self.d.slide("Overview", self.t("exec.title", grade=overall.grade), notes)
        box = self.d.content
        hero = Box(box.x, box.y, inches(3.0), inches(3.0))
        self.d.card(slide, hero, self.d.theme.grade_token(overall.grade, background=True))
        self.d.text(
            slide,
            Box(hero.x, hero.y + inches(0.2), hero.w, inches(2.0)),
            [
                Para((Run(overall.grade, bold=True, color=self.d.theme.grade_token(overall.grade)),), "hero"),
                Para.of(f"Score {self.t.number(overall.score)} / 100", "body", color="text-secondary"),
            ],
        )
        right = Box(hero.x + hero.w + inches(0.4), box.y, box.w - hero.w - inches(0.4), box.h)
        paragraphs = [Para.of(overall.verdict or self.t("grade"), "subtitle", bold=True, color="brand-900")]
        paragraphs += [Para.of(f"• {s.text}", "body") for s in sentences]
        if overall.capped and overall.cap_reason:
            paragraphs.append(Para.of(overall.cap_reason, "small", color="warning-text"))
        self.d.text(slide, right, paragraphs)
        self.d.finish(slide)

    def kpis(self) -> None:
        rows: list[list[Cell]] = []
        notes: list[str] = []
        for score in self.r.dimensions:
            label = self.t.dimension(score.dimension)
            if not score.dimension.is_iso25010:
                label += f" ({self.t('kpi.not_iso')})"
            rows.append(
                [
                    Cell(label, bold=True),
                    Cell(
                        score.grade or "–",
                        fill=self.d.theme.grade_token(score.grade, background=True) if score.grade else None,
                        color=self.d.theme.grade_token(score.grade),
                        bold=True,
                    ),
                    Cell(self.t.number(score.score)),
                    Cell(trend_text(self.d, score.trend)),
                    Cell(self.t.percent(score.confidence)),
                ]
            )
            sources = sorted({s.source for s in score.sub_ratings})
            notes.append(
                f"{label}: {self.t('kpi.grade')} {score.grade or '–'}, Score {self.t.number(score.score)}. "
                f"{score.reason or ''} {('Quellen: ' + ', '.join(sources)) if sources else ''}".strip()
            )
        slide = self.d.slide(
            "Overview",
            self.t("kpi.title"),
            "\n".join(notes)
            + "\nTrendpfeile nur außerhalb des Rauschbands; „–“ = kein Vergleichspunkt (nie 0)."
            + self._sources("ISO/IEC 25010", "Alves et al. 2010/2011 (Schwellwerte)"),
        )
        box = self.d.content
        self.d.table(
            slide,
            Box(box.x, box.y, box.w, inches(0.5) * (len(rows) + 1)),
            [
                self.t("kpi.dimension"),
                self.t("kpi.grade"),
                self.t("kpi.score"),
                self.t("kpi.trend"),
                self.t("kpi.confidence"),
            ],
            rows,
            [3.2, 1.0, 1.0, 2.0, 1.2],
            role="body",
        )
        self.d.finish(slide)

    def _score_points(self) -> list[tuple[datetime, float | None]]:
        series = self.c.timeline.score_series if self.c.timeline is not None else None
        if series is None and self.c.series is not None:
            series = next((s for s in self.c.series.series if s.metric_id == "score:overall"), None)
        return [(p.date, p.value) for p in series.points] if series is not None else []

    def _cutoff(self) -> tuple[datetime | None, str | None]:
        label = self.c.timeline.cutoff_label if self.c.timeline is not None else None
        if self.c.series is not None:
            event = next((e for e in self.c.series.events if e.kind == "cutoff"), None)
            if event is not None:
                return event.date, label or event.label
        if label:
            for pattern in ("%d.%m.%Y", "%Y-%m-%d"):
                try:
                    return datetime.strptime(label, pattern).replace(
                        tzinfo=self.r.meta.head_date.tzinfo
                    ), label
                except ValueError:
                    continue
        return None, label

    def timeline(self) -> None:
        points = self._score_points()
        cutoff, cutoff_label = self._cutoff()
        notes = (
            "Score-Verlauf über die Snapshots (gleiche Pipeline je Snapshot, Abschnitt BE-25). "
            "Lücken = nicht ermittelbar (nie 0)."
            + (f" Stichtag {cutoff_label}: Farbwechsel der Linie." if cutoff_label else "")
            + self._sources("BE-25 Zeitreihe")
        )
        slide = self.d.slide("Chart", self.t("timeline.title"), notes)
        box = self.d.content
        if len(points) < 2:
            self.d.text(slide, box, [Para.of(self.t("timeline.empty"), "body", color="text-secondary")])
            self.d.finish(slide)
            return
        categories = [format_date(p[0], self.t.locale) for p in points]
        if cutoff is not None and any(p[0] < cutoff for p in points) and any(p[0] >= cutoff for p in points):
            last_before = max(i for i, p in enumerate(points) if p[0] < cutoff)
            before = [p[1] if i <= last_before else None for i, p in enumerate(points)]
            after = [p[1] if i >= last_before else None for i, p in enumerate(points)]
            series = [
                (f"{self.t('timeline.series')} – {self.t('timeline.before')}", before, "chart-1"),
                (f"{self.t('timeline.series')} – {self.t('timeline.after')}", after, "chart-3"),
            ]
        else:
            series = [(self.t("timeline.series"), [p[1] for p in points], "chart-1")]
        chart_box = Box(box.x, box.y, box.w, box.h - inches(0.6))
        self.d.line_chart(slide, chart_box, categories, series)
        if cutoff_label:
            self.d.text(
                slide,
                Box(box.x, box.y + box.h - inches(0.5), box.w, inches(0.5)),
                [Para.of(self.t("timeline.cutoff", label=cutoff_label), "caption", color="text-secondary")],
            )
        self.d.finish(slide)

    def fix_first(self) -> None:
        notes = [
            "Reihenfolge = Priorität aus Wirkung, Aufwand und Schwere (BE-24); das LLM beeinflusst sie nie (E-03). "
            "Wirkung = erwartete Wirkung (Simulation)."
        ]
        rows: list[list[Cell]] = []
        for card in self.cards:
            link = self._link(card.fingerprint)
            title = card.title + (f" ({self.t('finding.candidate')})" if card.is_candidate else "")
            rows.append(
                [
                    Cell(str(card.rank or len(rows) + 1)),
                    Cell(title, link=link),
                    Cell(self.t.dimension(card.dimension)),
                    Cell(impact_text(self.d, card.impact)),
                    Cell(card.effort.value if card.effort else "–"),
                    Cell(posixpath.basename(card.primary_span.path) if card.primary_span else "–", link=link),
                ]
            )
            notes.append(f"{card.rank}. {card.rule_id} {card.title}: {card.summary} {link or ''}".strip())
        slide = self.d.slide("Findings", self.t("fix.title"), "\n".join(notes))
        box = self.d.content
        if not rows:
            self.d.text(slide, box, [Para.of(self.t("fix.empty"), "body")])
        else:
            self.d.table(
                slide,
                Box(box.x, box.y, box.w, inches(0.55) * (len(rows) + 1)),
                [
                    self.t("fix.rank"),
                    self.t("fix.finding"),
                    self.t("fix.dimension"),
                    self.t("fix.impact"),
                    self.t("fix.effort"),
                    self.t("fix.link"),
                ],
                rows,
                [0.5, 4.6, 1.8, 1.9, 0.9, 2.3],
            )
        self.d.finish(slide)

    def finding_detail(self, card: FindingCardData) -> None:
        finding = self.c.finding(card.fingerprint)
        link = self._link(card.fingerprint)
        facts = finding.facts if finding is not None else ()
        fix = self._fix_text(finding)
        literature = ", ".join(finding.literature) if finding is not None and finding.literature else ""
        notes = (
            f"{card.rule_id} · {card.title}\n{card.summary}\n"
            + "\n".join(f"- {f.label}" for f in facts)
            + (f"\n{self.t('finding.fix')}: {fix}" if fix else "")
            + (
                f"\nLLM-Einschätzung ({finding.judgement.provenance}): {finding.judgement.text}"
                if finding and finding.judgement
                else ""
            )
            + (f"\nPermalink: {link}" if link else "")
            + self._sources(literature, f"Regel {card.rule_id} (Methodik-Seite)")
        )
        slide = self.d.slide("FindingDetail", f"{card.rank or ''}. {card.title}".strip(". "), notes)
        box = self.d.content
        left = Box(box.x, box.y, box.w * 45 // 100, box.h)
        right = Box(left.x + left.w + inches(0.3), box.y, box.w - left.w - inches(0.3), box.h)
        paragraphs = [
            Para.of(
                f"{card.rule_id} · {self.t.dimension(card.dimension)} · {card.severity.value}"
                + (f" · {self.t('finding.candidate')}" if card.is_candidate else ""),
                "caption",
                color="text-secondary",
            ),
            Para.of(card.summary, "body", limit=240),
            Para.of(self.t("finding.facts"), "heading", bold=True, color="brand-900"),
        ]
        paragraphs += [Para.of(f"• {f.label}", "small", limit=160) for f in facts[:5]]
        paragraphs += [
            Para.of(self.t("finding.fix"), "heading", bold=True, color="brand-900"),
            Para.of(fix or self.t("finding.no_fix"), "small", limit=260),
        ]
        if card.impact is not None:
            paragraphs.append(Para.of(f"{self.t('fix.impact')}: {impact_text(self.d, card.impact)}", "small"))
        if link:
            paragraphs.append(Para.of(self.t("finding.link"), "small", link=link, bold=True))
        self.d.text(slide, left, paragraphs)
        snippet = self.c.snippet_for(finding) if finding is not None else None
        if snippet is not None:
            span = finding.primary_span if finding is not None else None
            focus = span.start_line if span is not None else None
            self.d.text(
                slide,
                Box(right.x, right.y, right.w, inches(0.35)),
                [
                    Para.of(
                        f"{self.t('finding.code')}: {snippet.path}:{snippet.start_line}",
                        "caption",
                        color="text-secondary",
                        link=link,
                    )
                ],
            )
            self.d.code(
                slide,
                Box(right.x, right.y + inches(0.4), right.w, right.h - inches(0.4)),
                snippet.content,
                snippet.start_line,
                focus,
            )
        else:
            self.d.text(
                slide, right, [Para.of(self.t("finding.no_snippet"), "small", color="text-secondary")]
            )
        self.d.finish(slide)

    def _fix_text(self, finding: Finding | None) -> str:
        if finding is None:
            return ""
        if finding.fix is not None and finding.fix.text:
            return finding.fix.text
        if finding.judgement is not None and finding.judgement.suggested_fix:
            return finding.judgement.suggested_fix
        measure = next(
            (m for m in self.r.plan.measures if finding.fingerprint in m.finding_fingerprints), None
        )
        return measure.title if measure is not None else ""

    def architecture(self) -> None:
        arch = self.r.architecture
        insights = self.c.architecture
        confidence = self.t.percent(arch.confidence)
        notes = (
            f"Erkannter Stil {arch.style} mit {confidence} Konfidenz"
            + (
                ", Alternativen: "
                + ", ".join(f"{a.style} ({self.t.percent(a.fit)})" for a in arch.alternatives)
                if arch.alternatives
                else ""
            )
            + f". {arch.module_count} Module."
            + (f" {len(insights.cycles)} Zyklen." if insights is not None else "")
            + self._sources("BE-10 Architekturerkennung", "Martin 2002 (Clean Architecture)")
        )
        slide = self.d.slide("Image", self.t("arch.title", style=arch.style, confidence=confidence), notes)
        box = self.d.content
        image_box = Box(box.x, box.y, box.w * 62 // 100, box.h)
        blob = self.images.get("module_graph") or next(iter(self.images.values()), None)
        if blob is None or not self.d.picture(slide, image_box, blob):
            self.d.text(slide, image_box, [Para.of(self.t("arch.no_image"), "body", color="text-secondary")])
        side = Box(image_box.x + image_box.w + inches(0.3), box.y, box.w - image_box.w - inches(0.3), box.h)
        paragraphs = [
            Para.of(self.t("arch.modules"), "caption", color="text-secondary"),
            Para.of(str(arch.module_count), "kpi", bold=True),
        ]
        if insights is not None:
            paragraphs += [
                Para.of(self.t("arch.cycles"), "caption", color="text-secondary"),
                Para.of(
                    str(len(insights.cycles)),
                    "kpi",
                    bold=True,
                    color="graph-cycle" if insights.cycles else None,
                ),
            ]
        if arch.layers:
            paragraphs += [
                Para.of(self.t("arch.layers"), "caption", color="text-secondary"),
                Para.of(" → ".join(arch.layers), "small"),
            ]
        if arch.alternatives:
            paragraphs += [
                Para.of(self.t("arch.alternatives"), "caption", color="text-secondary"),
                Para.of(
                    ", ".join(f"{a.style} ({self.t.percent(a.fit)})" for a in arch.alternatives), "small"
                ),
            ]
        self.d.text(slide, side, paragraphs)
        self.d.finish(slide)

    def hotspots(self) -> None:
        view = self.c.hotspots
        hotspots = sorted(view.hotspots, key=lambda h: h.rank)[:HOTSPOT_N] if view is not None else []
        calibration = self.r.calibration.statement if self.r.calibration is not None else ""
        pareto = view.pareto_statement if view is not None and view.pareto_statement else ""
        notes = (
            "Hotspot = Änderungshäufigkeit × Komplexität (Tornhill). "
            + "\n".join(
                f"{h.rank}. {h.file_id.removeprefix('file:')}: {h.revisions} Änderungen, {h.complexity_metric} {self.t.number(h.complexity)}"
                for h in hotspots
            )
            + (f"\n{pareto}" if pareto else "")
            + (f"\n{self.t('hot.calibration')}: {calibration}" if calibration else "")
            + self._sources(
                "Tornhill 2015 (Your Code as a Crime Scene)", "Kalibrierung gegen Bugfix-Historie (BE-14)"
            )
        )
        slide = self.d.slide("Chart", self.t("hot.title"), notes)
        box = self.d.content
        if not hotspots:
            self.d.text(slide, box, [Para.of(self.t("hot.empty"), "body", color="text-secondary")])
            self.d.finish(slide)
            return
        chart_box = Box(box.x, box.y, box.w * 64 // 100, box.h)
        self.d.bar_chart(
            slide,
            chart_box,
            [clip(posixpath.basename(h.file_id.removeprefix("file:")), 40) for h in hotspots],
            [(self.t("hot.series"), [h.hotspot_score for h in hotspots], "chart-1")],
            horizontal=True,
        )
        side = Box(chart_box.x + chart_box.w + inches(0.3), box.y, box.w - chart_box.w - inches(0.3), box.h)
        paragraphs = []
        if pareto:
            paragraphs.append(Para.of(pareto, "subtitle", bold=True, color="brand-900"))
        if calibration:
            paragraphs += [
                Para.of(self.t("hot.calibration"), "caption", color="text-secondary"),
                Para.of(calibration, "small"),
            ]
        if paragraphs:
            self.d.text(slide, side, paragraphs)
        self.d.finish(slide)

    def drift(self) -> None:
        view = self.c.timeline
        teaser = self.c.overview.drift_teaser if self.c.overview is not None else None
        cutoff_label = view.cutoff_label if view is not None else None
        rows = [
            [
                Cell(d.metric_id),
                Cell(
                    self.t(f"drift.{d.status}"),
                    color={
                        "good": "drift-good",
                        "bad": "drift-bad",
                        "emerging_good": "drift-good",
                        "emerging_bad": "drift-bad",
                    }.get(d.status, "drift-neutral"),
                    bold=d.status in ("good", "bad"),
                ),
                Cell(self.t.number(d.delta_vs_baseline)),
                Cell(f"{self.t.number(d.band.lower)} – {self.t.number(d.band.upper)}" if d.band else "–"),
            ]
            for d in (view.drift if view is not None else ())
        ][:10]
        notes = (
            "Baseline-Band = Median ± max(2·1,4826·MAD, 5 % des Medians) über das Baseline-Jahr; "
            "Drift ist nicht automatisch schlecht."
            + (f" Stichtag: {cutoff_label}." if cutoff_label else "")
            + self._sources("Rousseeuw & Croux 1993 (MAD)", "BE-25 Drift")
        )
        slide = self.d.slide(
            "Chart", self.t("drift.title") + (f" ({cutoff_label})" if cutoff_label else ""), notes
        )
        box = self.d.content
        top = box.y
        if teaser is not None:
            self.d.text(
                slide,
                Box(box.x, top, box.w, inches(0.5)),
                [
                    Para.of(
                        self.t("drift.summary", bad=teaser.bad, good=teaser.good, since=teaser.since_label),
                        "subtitle",
                        bold=True,
                    )
                ],
            )
            top += inches(0.7)
        if rows:
            self.d.table(
                slide,
                Box(box.x, top, box.w, inches(0.45) * (len(rows) + 1)),
                [self.t("drift.metric"), self.t("drift.status"), self.t("drift.delta"), self.t("drift.band")],
                rows,
                [3.0, 2.0, 1.6, 2.4],
            )
        else:
            self.d.text(
                slide,
                Box(box.x, top, box.w, inches(1)),
                [Para.of(self.t("drift.empty"), "body", color="text-secondary")],
            )
        self.d.finish(slide)

    def plan(self) -> None:
        plan = self.r.plan
        measures = {m.id: m for m in plan.measures}
        steps = sorted(plan.steps, key=lambda s: s.rank)
        statement = plan.statement or " → ".join(plan.grade_path) or self.t("plan.empty")
        notes = (
            f"{statement}. Alle Wirkungen sind erwartete Wirkungen (Simulation, BE-22) mit Annahmen je Maßnahme.\n"
            + "\n".join(
                f"{m.title}: {m.rationale} Annahmen: {'; '.join(m.assumptions) or '–'}" for m in plan.measures
            )
            + self._sources("BE-22 Simulation", *sorted({lit for m in plan.measures for lit in m.literature}))
        )
        slide = self.d.slide("Chart", self.t("plan.title", statement=statement), notes)
        box = self.d.content
        if not steps:
            self.d.text(slide, box, [Para.of(self.t("plan.empty"), "body")])
            self.d.finish(slide)
            return
        start = overall_impact(steps[0].cumulative_impact)
        values: list[float | None] = [start.from_score if start else self.r.overall.score]
        categories = [self.t("plan.start")]
        for step in steps:
            impact = overall_impact(step.cumulative_impact)
            values.append(impact.to_score if impact else None)
            categories.append(f"{step.rank}" + (f" ({impact.to_grade})" if impact else ""))
        chart_box = Box(box.x, box.y, box.w * 45 // 100, box.h)
        self.d.line_chart(slide, chart_box, categories, [(self.t("plan.series"), values, "chart-2")])
        rows = []
        for step in steps[:8]:
            measure = measures.get(step.measure_id)
            if measure is None:
                continue
            rows.append(
                [
                    Cell(str(step.rank)),
                    Cell(measure.title),
                    Cell(impact_text(self.d, overall_impact(measure.expected_impact))),
                    Cell(measure.effort.value),
                ]
            )
        table_box = Box(
            chart_box.x + chart_box.w + inches(0.3),
            box.y,
            box.w - chart_box.w - inches(0.3),
            inches(0.5) * (len(rows) + 1),
        )
        if rows:
            self.d.table(
                slide,
                table_box,
                ["#", self.t("plan.measure"), self.t("plan.impact"), self.t("plan.effort")],
                rows,
                [0.4, 3.6, 1.8, 0.8],
            )
        self.d.finish(slide)

    def security(self) -> None:
        view = self.c.security
        vulns = (
            sorted(view.vulnerabilities, key=lambda v: (-v.priority, v.osv_id))[:8]
            if view is not None
            else []
        )
        notes = (
            "Erreichbarkeit mit Stufe (deklariert < importiert < Symbol erreicht) und Konfidenz; "
            "EPSS/KEV aus Datenschnappschüssen."
            + ("\n" + "\n".join(view.coverage_notes) if view is not None and view.coverage_notes else "")
            + self._sources("OSV.dev", "FIRST EPSS", "CISA KEV", "CVSS v3.1/v4.0")
        )
        slide = self.d.slide("Findings", self.t("sec.title"), notes)
        box = self.d.content
        top = box.y
        if vulns:
            rows = [
                [
                    Cell(f"{v.package} {v.version or ''}".strip()),
                    Cell(v.osv_id),
                    Cell(v.severity.value, color=f"severity-{v.severity.value}", bold=True),
                    Cell(
                        f"{self.t('reach.' + v.reachability)} ({self.t.percent(v.reachability_confidence)})"
                    ),
                    Cell(", ".join(v.fixed_versions) or "–"),
                ]
                for v in vulns
            ]
            self.d.table(
                slide,
                Box(box.x, top, box.w, inches(0.45) * (len(rows) + 1)),
                [
                    self.t("sec.package"),
                    self.t("sec.id"),
                    self.t("sec.severity"),
                    self.t("sec.reach"),
                    self.t("sec.fix"),
                ],
                rows,
                [2.6, 2.2, 1.2, 2.4, 1.6],
            )
            top += inches(0.45) * (len(rows) + 1) + inches(0.2)
        else:
            self.d.text(
                slide,
                Box(box.x, top, box.w, inches(0.6)),
                [Para.of(self.t("sec.empty"), "subtitle", color="success-text")],
            )
            top += inches(0.8)
        if view is not None:
            extra = [
                Para.of(
                    self.t(
                        "sec.other", secrets=len(view.secrets), sast=len(view.sast), config=len(view.config)
                    ),
                    "body",
                )
            ]
            extra += [Para.of(note, "caption", color="text-secondary") for note in view.coverage_notes[:3]]
            self.d.text(slide, Box(box.x, top, box.w, inches(1.2)), extra)
        self.d.finish(slide)

    def trust(self) -> None:
        meta = self.r.meta
        method = self.c.methodology
        tools = method.tool_versions if method is not None else meta.tool_versions
        snapshots = method.data_snapshots if method is not None else meta.data_snapshots
        robustness = method.robustness if method is not None and method.robustness else meta.robustness
        llm = meta.llm_usage
        coverage = meta.coverage
        languages = (
            ", ".join(f"{lang.language} ({lang.tier.value}, {lang.files})" for lang in coverage.languages)
            or "–"
        )
        rows = [
            [
                Cell(self.t("trust.tools"), bold=True),
                Cell(", ".join(f"{k} {v}" for k, v in sorted(tools.items())) or "–"),
            ],
            [
                Cell(self.t("trust.data"), bold=True),
                Cell(
                    ", ".join(f"{s.source} {format_date(s.fetched_at, self.t.locale)}" for s in snapshots)
                    or self.t("trust.no_snapshots")
                ),
            ],
            [
                Cell(self.t("trust.determinism"), bold=True),
                Cell(
                    method.determinism
                    if method is not None
                    else f"config {meta.config_hash[:12]}, pipeline {meta.pipeline_version}"
                ),
            ],
            [
                Cell(self.t("trust.robustness"), bold=True),
                Cell(
                    self.t(
                        "trust.robustness_value",
                        jaccard=self.t.number(robustness.top10_jaccard, 2),
                        equal=self.t("yes") if robustness.report_hash_equal else self.t("no"),
                    )
                    if robustness is not None
                    else self.t("trust.robustness_none")
                ),
            ],
            [
                Cell(self.t("trust.llm"), bold=True),
                Cell(
                    self.t(
                        "trust.llm_value",
                        calls=llm.calls,
                        cost=self.t.number(llm.cost_eur, 2),
                        provider=llm.provider or "–",
                    )
                    if llm.enabled
                    else self.t("trust.llm_off")
                ),
            ],
            [
                Cell(self.t("trust.coverage"), bold=True),
                Cell(
                    self.t(
                        "trust.coverage_value",
                        languages=languages,
                        rate=self.t.percent(coverage.import_resolution_rate),
                    )
                ),
            ],
        ]
        promise = (
            method.security_promise
            if method is not None
            else "Es wurde kein Code des analysierten Repositorys ausgeführt."
        )
        notes = (
            f"{promise} Pipeline {meta.pipeline_version}, Konfiguration {meta.config_hash}. "
            + (
                "Lücken: " + "; ".join(f"{g.step_id} ({g.status}): {g.reason}" for g in coverage.gaps)
                if coverage.gaps
                else ""
            )
            + self._sources("Abschnitt 2 (Determinismus, Ehrlichkeit)", "Methodik-Seite")
        )
        slide = self.d.slide("Appendix", self.t("trust.title"), notes)
        box = self.d.content
        self.d.table(
            slide,
            Box(box.x, box.y, box.w, inches(0.5) * len(rows) + inches(0.5)),
            [self.t("trust.aspect"), self.t("trust.value")],
            rows,
            [2.2, 7.8],
        )
        footer = [Para.of(promise, "subtitle", bold=True, color="success-text")]
        if coverage.stubbed_keys:
            footer.append(
                Para.of(
                    self.t("trust.stubbed", count=len(coverage.stubbed_keys)),
                    "body",
                    bold=True,
                    color="danger-text",
                )
            )
        self.d.text(slide, Box(box.x, box.y + box.h - inches(0.9), box.w, inches(0.9)), footer)
        self.d.finish(slide)

    def next_steps(self) -> None:
        plan = self.r.plan
        measures = {m.id: m for m in plan.measures}
        ordered = [
            measures[s.measure_id]
            for s in sorted(plan.steps, key=lambda s: s.rank)
            if s.measure_id in measures
        ]
        ordered = ordered or list(plan.measures)
        literature_ids: list[str] = []
        for card in self.cards:
            finding = self.c.finding(card.fingerprint)
            literature_ids += list(finding.literature) if finding is not None else []
            if self.c.methodology is not None:
                rule = next((r for r in self.c.methodology.rules if r.id == card.rule_id), None)
                literature_ids += list(rule.literature) if rule is not None else []
        for measure in ordered[:3]:
            literature_ids += list(measure.literature)
        citations = (
            {lit.id: lit.citation for lit in self.c.methodology.literature} if self.c.methodology else {}
        )
        cited = [citations[i] for i in dict.fromkeys(literature_ids) if i in citations][:6]
        notes = (
            "Nächste Schritte = die ersten Maßnahmen des Plans (größte erwartete Wirkung je Aufwand).\n"
            + "\n".join(f"- {m.title}: {m.rationale}" for m in ordered[:5])
            + ("\n\nLiteratur:\n" + "\n".join(cited) if cited else "")
        )
        slide = self.d.slide("Appendix", self.t("next.title"), notes)
        box = self.d.content
        half = box.w // 2 - inches(0.15)
        steps = [Para.of(self.t("next.steps"), "subtitle", bold=True, color="brand-900")]
        steps += [
            Para.of(f"{i}. {m.title} ({self.t('plan.effort')} {m.effort.value})", "body", limit=160)
            for i, m in enumerate(ordered[:3], start=1)
        ] or [Para.of(self.t("next.none"), "body")]
        self.d.text(slide, Box(box.x, box.y, half, box.h), steps)
        literature = [Para.of(self.t("next.literature"), "subtitle", bold=True, color="brand-900")]
        literature += [Para.of(c, "caption", limit=220) for c in cited] or [
            Para.of("Methodik-Seite: Regeln, Schwellwerte und Quellen.", "caption")
        ]
        self.d.text(slide, Box(box.x + half + inches(0.3), box.y, half, box.h), literature)
        self.d.finish(slide)
