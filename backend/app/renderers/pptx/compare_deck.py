"""Comparison deck (Steckbrief EX-01): title, verdict, waterfall, dimension deltas, architecture diff, new and
resolved findings, AI-era indicators (survival curves), methodology."""

from datetime import datetime

from app.domain.models.common import Dimension
from app.domain.models.comparison import Comparison
from app.renderers.pptx.context import DeckContext
from app.renderers.pptx.kit import Box, Cell, Deck, Para, inches


def _date(value: datetime | None, locale: str) -> str:
    if value is None:
        return "–"
    return value.strftime("%Y-%m-%d") if locale == "en" else value.strftime("%d.%m.%Y")


class ComparisonDeck:
    def __init__(self, deck: Deck, comparison: Comparison, context: DeckContext) -> None:
        self.d = deck
        self.t = deck.t
        self.c = comparison
        self.ctx = context

    def build(self) -> None:
        self.title()
        self.verdict()
        self.waterfall()
        self.dimensions()
        self.architecture()
        self.findings()
        self.era()
        self.methodology()

    def _side(self, which: str) -> str:
        side = self.c.base if which == "base" else self.c.head
        sha = side.commit_sha[:7] if side.commit_sha else "–"
        return f"{sha} ({_date(side.commit_date, self.t.locale)}, {side.grade or '–'})"

    def title(self) -> None:
        subtitle = f"{self._side('base')} → {self._side('head')}" + (
            f" · {self.c.preset}" if self.c.preset else ""
        )
        slide = self.d.slide(
            "Title",
            self.t("deck.compare_title"),
            f"{self.t('deck.compare_title')}: {subtitle}. {self.c.verdict.reasoning}"
            + (f"\nDiff: {self.c.compare_url}" if self.c.compare_url else ""),
        )
        self.d.fill_placeholder(
            slide, 1, [Para.of(subtitle, "subtitle", color="text-secondary", link=self.c.compare_url)]
        )
        self.d.finish(slide)

    def verdict(self) -> None:
        verdict = self.c.verdict
        kind = self.t(f"verdict.{verdict.kind}")
        significance = self.t("cmp.significant") if verdict.significant else self.t("cmp.not_significant")
        slide = self.d.slide(
            "Overview",
            self.t("cmp.verdict", kind=kind),
            f"{verdict.reasoning} ({verdict.reasoning_provenance}). Signifikanz per Bootstrap/Permutation (BE-26)."
            "\n\nQuellen: Efron 1979 (Bootstrap)",
        )
        box = self.d.content
        token = {"improved": "drift-good", "worsened": "drift-bad"}.get(verdict.kind, "drift-neutral")
        self.d.text(
            slide,
            box,
            [
                Para.of(kind, "kpi", bold=True, color=token),
                Para.of(significance, "caption", color="text-secondary"),
                Para.of(verdict.reasoning, "body"),
                Para.of(f"{self._side('base')} → {self._side('head')}", "small", color="text-secondary"),
            ],
        )
        self.d.finish(slide)

    def waterfall(self) -> None:
        """Native waterfall: stacked columns with an invisible base series (Steckbrief)."""
        wf = self.c.waterfall
        categories = [self.t("cmp.base")]
        base: list[float | None] = [0.0]
        value: list[float | None] = [wf.base_rating]
        up: list[float | None] = [None]
        down: list[float | None] = [None]
        running = wf.base_rating
        for item in wf.items:
            categories.append(self.t.dimension(item.dimension))
            if item.contribution >= 0:
                base.append(running)
                up.append(item.contribution)
                down.append(None)
            else:
                base.append(running + item.contribution)
                up.append(None)
                down.append(-item.contribution)
            value.append(None)
            running += item.contribution
        categories.append(self.t("cmp.head"))
        base.append(0.0)
        value.append(wf.head_rating)
        up.append(None)
        down.append(None)
        notes = (
            "Beitrag je Dimension = Gewicht × Δ-Rating; die Beiträge summieren sich exakt zur Gesamtveränderung.\n"
            + "\n".join(
                f"{self.t.dimension(i.dimension)}: w={self.t.number(i.weight, 2)}, Δ={self.t.number(i.delta_rating, 2)}, "
                f"Beitrag {self.t.number(i.contribution, 3)}"
                for i in wf.items
            )
        )
        slide = self.d.slide("Chart", self.t("cmp.waterfall"), notes)
        self.d.bar_chart(
            slide,
            self.d.content,
            categories,
            [
                ("", base, None),
                (self.t("cmp.value"), value, "chart-1"),
                (self.t("cmp.up"), up, "drift-good"),
                (self.t("cmp.down"), down, "drift-bad"),
            ],
            stacked=True,
        )
        self.d.finish(slide)

    def dimensions(self) -> None:
        rows = []
        for delta in self.c.dimension_deltas:
            try:
                label = self.t.dimension(Dimension(delta.metric_id))
            except ValueError:
                label = delta.metric_id
            token = None
            if delta.delta is not None and not delta.within_noise:
                token = "drift-good" if delta.delta > 0 else "drift-bad"
            rows.append(
                [
                    Cell(label, bold=True),
                    Cell(self.t.number(delta.base)),
                    Cell(self.t.number(delta.head)),
                    Cell(self.t.number(delta.delta), color=token, bold=token is not None),
                ]
            )
        slide = self.d.slide(
            "Comparison",
            self.t("cmp.dims"),
            "Deltas außerhalb des Rauschbands sind farbig markiert; „–“ = nicht vergleichbar (nie 0).",
        )
        box = self.d.content
        if rows:
            self.d.table(
                slide,
                Box(box.x, box.y, box.w, inches(0.5) * (len(rows) + 1)),
                [self.t("cmp.metric"), self.t("cmp.before"), self.t("cmp.after"), self.t("cmp.delta")],
                rows,
                [3, 1.5, 1.5, 1.5],
                role="body",
            )
        else:
            self.d.text(slide, box, [Para.of("–", "body")])
        self.d.finish(slide)

    def architecture(self) -> None:
        arch = self.c.architecture
        groups = [
            ("cmp.arch.added", arch.added_edges),
            ("cmp.arch.removed", arch.removed_edges),
            ("cmp.arch.new_cycles", arch.new_cycles),
            ("cmp.arch.resolved_cycles", arch.resolved_cycles),
            ("cmp.arch.new_violations", arch.new_violations),
            ("cmp.arch.resolved_violations", arch.resolved_violations),
        ]
        notes = (
            f"Drift-Klasse {arch.drift_class}. Propagation-Cost-Δ {self.t.number(arch.propagation_cost_delta, 3)}, "
            f"Jaccard-Distanz der Kantenmenge {self.t.number(arch.edge_set_jaccard_distance, 2)}.\n"
            + "\n".join(f"{self.t(key)}: {', '.join(items) or '–'}" for key, items in groups)
            + "\n\nQuellen: MacCormack et al. 2006 (Propagation Cost)"
        )
        slide = self.d.slide("Comparison", self.t("cmp.arch", drift_class=arch.drift_class), notes)
        box = self.d.content
        half = box.w // 2 - inches(0.15)
        for column, chunk in enumerate((groups[:3], groups[3:])):
            paragraphs: list[Para] = []
            for key, items in chunk:
                paragraphs.append(
                    Para.of(f"{self.t(key)} ({len(items)})", "heading", bold=True, color="brand-900")
                )
                paragraphs += [Para.of(f"• {item}", "small", limit=100) for item in items[:4]]
                if len(items) > 4:
                    paragraphs.append(Para.of(f"… +{len(items) - 4}", "caption", color="text-secondary"))
            self.d.text(slide, Box(box.x + column * (half + inches(0.3)), box.y, half, box.h), paragraphs)
        self.d.finish(slide)

    def findings(self) -> None:
        order = {"new": 0, "resolved": 1, "changed": 2, "persisting": 3}
        relevant = sorted(
            (f for f in self.c.findings if f.status != "persisting"),
            key=lambda f: (order[f.status], f.rule_id, f.fingerprint),
        )
        rows = [
            [
                Cell(
                    self.t(f"status.{f.status}"),
                    color="drift-bad"
                    if f.status == "new"
                    else "drift-good"
                    if f.status == "resolved"
                    else None,
                    bold=True,
                ),
                Cell(f.rule_id),
                Cell(f.title or f.rule_id),
            ]
            for f in relevant[:10]
        ]
        notes = "\n".join(
            f"{f.status}: {f.rule_id} {f.title} {'; '.join(f.facts)}" for f in relevant
        ) or self.t("cmp.findings_empty")
        slide = self.d.slide("Findings", self.t("cmp.findings"), notes)
        box = self.d.content
        if rows:
            self.d.table(
                slide,
                Box(box.x, box.y, box.w, inches(0.45) * (len(rows) + 1)),
                [self.t("cmp.status"), self.t("cmp.rule"), self.t("cmp.title_col")],
                rows,
                [1.4, 1.4, 7.0],
            )
        else:
            self.d.text(slide, box, [Para.of(self.t("cmp.findings_empty"), "body")])
        self.d.finish(slide)

    def era(self) -> None:
        era = self.c.era
        survival = self.ctx.survival
        notes = (
            "KI-Indikatoren sind Indizien, keine Beweise (Abschnitt 2.5).\n"
            + ("\n".join(f"{s.label}: {s.evidence}" for s in era.signals) if era is not None else "")
            + (
                f"\nLog-Rank p = {self.t.number(survival.logrank_p, 3)}"
                if survival is not None and survival.logrank_p is not None
                else ""
            )
            + "\n\nQuellen: Kaplan & Meier 1958"
        )
        slide = self.d.slide("Chart", self.t("cmp.era"), notes)
        box = self.d.content
        has_curves = survival is not None and any(len(c.points) > 1 for c in survival.curves)
        signals = era.signals if era is not None else ()
        if not has_curves and not signals:
            self.d.text(slide, box, [Para.of(self.t("cmp.era_empty"), "body", color="text-secondary")])
            self.d.finish(slide)
            return
        table_w = box.w if not has_curves else box.w * 48 // 100
        if signals:
            rows = [
                [
                    Cell(s.label),
                    Cell(self.t.number(s.before, 2)),
                    Cell(self.t.number(s.after, 2)),
                    Cell(
                        s.direction or "–",
                        color={"better": "drift-good", "worse": "drift-bad"}.get(s.direction or ""),
                    ),
                ]
                for s in signals[:8]
            ]
            self.d.table(
                slide,
                Box(box.x, box.y, table_w, inches(0.45) * (len(rows) + 1)),
                [self.t("cmp.era_signal"), self.t("cmp.before"), self.t("cmp.after"), self.t("cmp.delta")],
                rows,
                [3, 1.2, 1.2, 1.2],
            )
        if has_curves and survival is not None:
            tokens = ("chart-1", "chart-3", "chart-2", "chart-4", "chart-5", "chart-6")
            chart_x = box.x + (table_w + inches(0.3) if signals else 0)
            chart_w = box.w - (table_w + inches(0.3) if signals else 0)
            self.d.xy_chart(
                slide,
                Box(chart_x, box.y, chart_w, box.h),
                [
                    (
                        curve.cohort,
                        [(float(p.days), p.survival) for p in curve.points],
                        tokens[i % len(tokens)],
                    )
                    for i, curve in enumerate(survival.curves)
                    if curve.points
                ],
            )
        self.d.finish(slide)

    def methodology(self) -> None:
        method = self.ctx.methodology
        lines = [
            "Waterfall: Beiträge w_d · Δrating_d summieren sich exakt zur Veränderung der Gesamtnote.",
            "Findings werden per Fingerprint bzw. Mitglieder-Überlappung zugeordnet (neu/behoben/verändert).",
            "Signifikanz über Bootstrap-Konfidenzintervalle; Werte im Rauschband gelten als unverändert.",
            "„–“ bedeutet nicht vergleichbar (z. B. Modul fehlt in einem Snapshot), nie 0.",
        ]
        if method is not None:
            lines.append(method.determinism)
            lines.append(method.security_promise)
        slide = self.d.slide("Appendix", self.t("cmp.method"), "\n".join(lines))
        self.d.text(slide, self.d.content, [Para.of(f"• {line}", "body") for line in lines])
        self.d.finish(slide)
