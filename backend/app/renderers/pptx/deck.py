"""Repo/system deck in pyramid order (Steckbrief EX-01) [POC: ``slides.py``]: summary, areas, history, fix first,
finding details, architecture, change hotspots, drift, top actions, vulnerabilities, trust."""

import posixpath
from collections.abc import Mapping, Sequence
from datetime import datetime

from app.domain.models.findings import Finding
from app.domain.models.report import Report
from app.domain.models.scores import GradeImpact, Trend
from app.domain.models.views import FindingCardData, HistoryPoint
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


def format_date(value: datetime) -> str:
    return value.strftime("%Y-%m-%d")


def impact_text(deck: Deck, impact: GradeImpact | None) -> str:
    if impact is None:
        return "–"
    delta = deck.t.number(impact.delta_score)
    sign = "+" if impact.delta_score >= 0 else ""
    return f"{deck.t.score(impact.from_score)}→{deck.t.score(impact.to_score)} ({sign}{delta})"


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
        return format_date(self.r.meta.head_date)

    def _sources(self, *items: str) -> str:
        lines = [line for line in items if line]
        return f"\n\n{self.t('notes.sources')}: " + "; ".join(lines) if lines else ""

    def _history(self, points: Sequence[HistoryPoint]) -> list[tuple[datetime, float | None]]:
        return [(p.date, p.value) for p in points]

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
        self.actions()
        self.security()
        self.trust()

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
            f"{self.t('score')} {self.t.score(overall.score)} / 100"
        )
        self.d.fill_placeholder(slide, 1, [Para.of(subtitle, "subtitle", color="text-secondary")])
        self.d.finish(slide)

    def executive(self) -> None:
        overall = self.r.overall
        score = self.t.score(overall.score)
        notes = (
            f"{overall.verdict}\n{self.r.summary.text} ({self.r.summary.provenance.value})"
            + self._sources("Scoring model BE-21 (section 11.5)", "Text templates BE-24")
        )
        slide = self.d.slide("Overview", self.t("exec.title", score=score), notes)
        box = self.d.content
        hero = Box(box.x, box.y, inches(3.0), inches(3.0))
        self.d.card(slide, hero, self.d.theme.score_token(overall.score, background=True))
        self.d.text(
            slide,
            Box(hero.x, hero.y + inches(0.2), hero.w, inches(2.0)),
            [
                Para((Run(score, bold=True, color=self.d.theme.score_token(overall.score)),), "hero"),
                Para.of(f"{self.t('score')} / 100", "body", color="text-secondary"),
            ],
        )
        right = Box(hero.x + hero.w + inches(0.4), box.y, box.w - hero.w - inches(0.4), box.h)
        paragraphs = [
            Para.of(overall.verdict or self.t("score"), "subtitle", bold=True, color="brand-900"),
            Para.of(self.r.summary.text, "body"),
        ]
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
                        self.t.score(score.score),
                        fill=self.d.theme.score_token(score.score, background=True),
                        color=self.d.theme.score_token(score.score),
                        bold=True,
                    ),
                    Cell(trend_text(self.d, score.trend)),
                    Cell(self.t.percent(score.confidence)),
                ]
            )
            sources = sorted({s.source for s in score.sub_ratings})
            notes.append(
                f"{label}: {self.t('kpi.score')} {self.t.score(score.score)}. "
                f"{score.reason or ''} {('Sources: ' + ', '.join(sources)) if sources else ''}".strip()
            )
        slide = self.d.slide(
            "Overview",
            self.t("kpi.title"),
            "\n".join(notes)
            + "\nTrend arrows only outside the noise band; “–” = no comparison point (never 0)."
            + self._sources("ISO/IEC 25010", "Alves et al. 2010/2011 (thresholds)"),
        )
        box = self.d.content
        self.d.table(
            slide,
            Box(box.x, box.y, box.w, inches(0.5) * (len(rows) + 1)),
            [self.t("kpi.dimension"), self.t("kpi.score"), self.t("kpi.trend"), self.t("kpi.confidence")],
            rows,
            [3.6, 1.4, 2.6, 1.4],
            role="body",
        )
        self.d.finish(slide)

    def _line_slide(
        self,
        title: str,
        series_name: str,
        points: list[tuple[datetime, float | None]],
        notes: str,
        empty: str,
    ) -> None:
        slide = self.d.slide("Chart", title, notes)
        box = self.d.content
        if len([p for p in points if p[1] is not None]) < 2:
            self.d.text(slide, box, [Para.of(empty, "body", color="text-secondary")])
            self.d.finish(slide)
            return
        history = self.c.overview.history if self.c.overview is not None else None
        cutoff = history.cutoff_date if history is not None else None
        categories = [format_date(p[0]) for p in points]
        if cutoff is not None and any(p[0] < cutoff for p in points) and any(p[0] >= cutoff for p in points):
            last_before = max(i for i, p in enumerate(points) if p[0] < cutoff)
            before = [p[1] if i <= last_before else None for i, p in enumerate(points)]
            after = [p[1] if i >= last_before else None for i, p in enumerate(points)]
            series = [
                (f"{series_name} – {self.t('timeline.before')}", before, "chart-1"),
                (f"{series_name} – {self.t('timeline.after')}", after, "chart-3"),
            ]
        else:
            series = [(series_name, [p[1] for p in points], "chart-1")]
        chart_box = Box(box.x, box.y, box.w, box.h - inches(0.6))
        self.d.line_chart(slide, chart_box, categories, series)
        if cutoff is not None:
            self.d.text(
                slide,
                Box(box.x, box.y + box.h - inches(0.5), box.w, inches(0.5)),
                [
                    Para.of(
                        self.t("timeline.cutoff", label=format_date(cutoff)),
                        "caption",
                        color="text-secondary",
                    )
                ],
            )
        self.d.finish(slide)

    def timeline(self) -> None:
        history = self.c.overview.history if self.c.overview is not None else None
        self._line_slide(
            self.t("timeline.title"),
            self.t("timeline.series"),
            self._history(history.overall) if history is not None else [],
            "Score over the snapshots (same pipeline per snapshot, BE-25). Gaps = not determinable (never 0)."
            + self._sources("BE-25 time series"),
            self.t("timeline.empty"),
        )

    def fix_first(self) -> None:
        notes = [
            "Order = priority from impact, effort and severity (BE-24); the LLM never changes it (E-03). "
            "Impact = expected impact (simulation)."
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
                f"\nLLM assessment ({finding.judgement.provenance}): {finding.judgement.text}"
                if finding and finding.judgement
                else ""
            )
            + (f"\nPermalink: {link}" if link else "")
            + self._sources(literature, f"Rule {card.rule_id}")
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
        return ""

    def architecture(self) -> None:
        arch = self.r.architecture
        confidence = self.t.percent(arch.confidence)
        notes = (
            f"Recognized style {arch.style} with {confidence} confidence"
            + (
                ", alternatives: "
                + ", ".join(f"{a.style} ({self.t.percent(a.fit)})" for a in arch.alternatives)
                if arch.alternatives
                else ""
            )
            + f". {arch.module_count} modules."
            + self._sources("BE-10 architecture recognition", "Martin 2002 (Clean Architecture)")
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
        changed = (
            sorted(
                (f for f in view.files if f.revisions),
                key=lambda f: (-(f.revisions or 0), f.file_id),
            )[:HOTSPOT_N]
            if view is not None
            else []
        )
        pareto = view.pareto_statement if view is not None and view.pareto_statement else ""
        notes = (
            "Change hotspots = the files changed most often in the history window (Tornhill). "
            + "\n".join(f"{f.file_id.removeprefix('file:')}: {f.revisions} changes" for f in changed)
            + (f"\n{pareto}" if pareto else "")
            + self._sources("Tornhill 2015 (Your Code as a Crime Scene)")
        )
        slide = self.d.slide("Chart", self.t("hot.title"), notes)
        box = self.d.content
        if not changed:
            self.d.text(slide, box, [Para.of(self.t("hot.empty"), "body", color="text-secondary")])
            self.d.finish(slide)
            return
        chart_box = Box(box.x, box.y, box.w * 64 // 100, box.h)
        self.d.bar_chart(
            slide,
            chart_box,
            [clip(posixpath.basename(f.file_id.removeprefix("file:")), 40) for f in changed],
            [(self.t("hot.series"), [float(f.revisions or 0) for f in changed], "chart-1")],
            horizontal=True,
        )
        if pareto:
            side = Box(
                chart_box.x + chart_box.w + inches(0.3), box.y, box.w - chart_box.w - inches(0.3), box.h
            )
            self.d.text(slide, side, [Para.of(pareto, "subtitle", bold=True, color="brand-900")])
        self.d.finish(slide)

    def drift(self) -> None:
        history = self.c.overview.history if self.c.overview is not None else None
        self._line_slide(
            self.t("drift.title"),
            self.t("drift.series"),
            self._history(history.drift_score) if history is not None else [],
            self.t("drift.explain")
            + " Baseline band = median ± max(2·1.4826·MAD, 5% of the median) over the baseline year."
            + self._sources("Rousseeuw & Croux 1993 (MAD)", "BE-25 drift"),
            self.t("drift.empty"),
        )

    def actions(self) -> None:
        view = self.c.actions
        actions = view.actions if view is not None else ()
        notes = (
            (
                f"Derived from the {view.findings_considered} most relevant findings ({view.provenance.value})."
                if view is not None
                else ""
            )
            + "\n"
            + "\n".join(f"{i}. {a.title}: {a.description}" for i, a in enumerate(actions, start=1))
        )
        slide = self.d.slide("Findings", self.t("actions.title"), notes.strip())
        box = self.d.content
        if not actions:
            self.d.text(slide, box, [Para.of(self.t("actions.empty"), "body")])
            self.d.finish(slide)
            return
        rows = [
            [
                Cell(str(i)),
                Cell(a.title, bold=True),
                Cell(str(len(a.finding_fingerprints))),
                Cell(a.effort.value if a.effort else "–"),
            ]
            for i, a in enumerate(actions, start=1)
        ]
        self.d.table(
            slide,
            Box(box.x, box.y, box.w, inches(0.6) * (len(rows) + 1)),
            ["#", self.t("actions.action"), self.t("actions.findings"), self.t("actions.effort")],
            rows,
            [0.5, 7.4, 1.3, 1.0],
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
            "Reachability with level (declared < imported < symbol reached) and confidence; "
            "EPSS/KEV from data snapshots."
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
        llm = meta.llm_usage
        coverage = meta.coverage
        languages = (
            ", ".join(f"{lang.language} ({lang.tier.value}, {lang.files})" for lang in coverage.languages)
            or "–"
        )
        rows = [
            [
                Cell(self.t("trust.tools"), bold=True),
                Cell(", ".join(f"{k} {v}" for k, v in sorted(meta.tool_versions.items())) or "–"),
            ],
            [
                Cell(self.t("trust.data"), bold=True),
                Cell(
                    ", ".join(f"{s.source} {format_date(s.fetched_at)}" for s in meta.data_snapshots)
                    or self.t("trust.no_snapshots")
                ),
            ],
            [
                Cell(self.t("trust.determinism"), bold=True),
                Cell(
                    self.t(
                        "trust.determinism_value",
                        config=meta.config_hash[:12],
                        pipeline=meta.pipeline_version,
                    )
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
        promise = self.t("trust.promise")
        notes = (
            f"{promise} Pipeline {meta.pipeline_version}, configuration {meta.config_hash}. "
            + (
                "Gaps: " + "; ".join(f"{g.step_id} ({g.status}): {g.reason}" for g in coverage.gaps)
                if coverage.gaps
                else ""
            )
            + self._sources("Section 2 (determinism, honesty)")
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
