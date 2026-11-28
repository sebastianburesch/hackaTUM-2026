"""Text blocks of BE-24 (Abschnitt 26: verdict, dimension reasons, management summary, methodology promises).

Jinja2 with ``StrictUndefined`` (``app.pipeline.rules.template_environment``) per locale. The blocks live in the
step package rather than ``rules/templates/explain/`` because steps have no template loader and the step cache
key does not include the rules version – a text change here bumps the step version instead.
"""

from typing import Any

from app.domain.models.common import Dimension, Grade
from app.pipeline.rules import template_environment

DIMENSION_LABELS: dict[str, dict[Dimension, str]] = {
    "de": {
        Dimension.MODULARITY: "Modularität",
        Dimension.ANALYSABILITY: "Analysierbarkeit",
        Dimension.MODIFIABILITY: "Änderbarkeit",
        Dimension.TESTABILITY: "Testbarkeit",
        Dimension.SECURITY: "Sicherheit",
        Dimension.KNOWLEDGE: "Wissensverteilung",
    },
    "en": {
        Dimension.MODULARITY: "Modularity",
        Dimension.ANALYSABILITY: "Analysability",
        Dimension.MODIFIABILITY: "Modifiability",
        Dimension.TESTABILITY: "Testability",
        Dimension.SECURITY: "Security",
        Dimension.KNOWLEDGE: "Knowledge distribution",
    },
}

GRADE_LABELS: dict[str, dict[Grade, str]] = {
    "de": {
        Grade.A: "Sehr gut",
        Grade.B: "Gut",
        Grade.C: "Befriedigend",
        Grade.D: "Ausreichend",
        Grade.E: "Mangelhaft",
    },
    "en": {
        Grade.A: "Very good",
        Grade.B: "Good",
        Grade.C: "Satisfactory",
        Grade.D: "Sufficient",
        Grade.E: "Poor",
    },
}

BLOCKS: dict[str, dict[str, str]] = {
    "de": {
        "verdict": (
            "Gesamtnote {{ grade }} ({{ label }}){% if capped %}, gedeckelt durch {{ capped }}{% endif %}: "
            "{% if weakest %}am schwächsten ist {{ weakest }}{% else %}keine Dimension bewertbar{% endif %}"
            "{% if top %}, zuerst angehen: {{ top }}{% endif %}."
        ),
        "dimension": (
            "{% if grade %}{{ name }}: Note {{ grade }}{% if metric %}, maßgeblich {{ metric }}"
            "{% if value is not none %} ({{ value }}){% endif %}{% endif %}.{% else %}{{ name }} ist nicht bewertet"
            "{% if missing %} – es fehlen {{ missing }}{% endif %}.{% endif %}"
            "{% if confidence < 1 and grade %} Konfidenz {{ confidence | pct(0) }}.{% endif %}"
        ),
        "critical": "Kritisch {% if many %}sind{% else %}ist{% endif %} {{ items }}.",
        "status": "Alle Dimensionen sind mindestens befriedigend: {{ items }}.",
        "first": "Zuerst angehen: {{ items }}.",
        "calibration": (
            "Die Hotspot-Metrik ist an der Historie belegt: Die Top-10-Hotspots hatten {{ lift | num(1) }}× so oft "
            "Bugfixes wie der Durchschnitt (Precision@10 {{ precision | pct(0) }})."
        ),
        "calibration_weak": (
            "Die Hotspot-Metrik ließ sich an der Historie nicht bestätigen (Lift {{ lift | num(1) }}); "
            "Hotspots sind hier ein schwaches Signal."
        ),
        "scope": (
            "Grundlage: {{ findings }} gruppierte Findings; Bewertungskonfidenz {{ confidence | pct(0) }}"
            "{% if stubbed %}, {{ stubbed }} Eingaben aus Platzhaltern{% endif %}."
        ),
        "plan": "{{ statement }}",
        "drift": "Seit dem Stichtag haben sich {{ bad }} Kennzahlen verschlechtert und {{ good }} verbessert.",
        "calibration_none": "Zu wenig Historie für eine Kalibrierung der Hotspot-Metrik.",
        "top_title": "Zuerst angehen",
        "plan_title": "Maßnahmenplan",
        "calibration_title": "Kalibrierung",
        "drift_title": "Verlauf",
        "verdict_title": "Gesamturteil",
        "determinism": (
            "Gleicher Commit, gleiche Konfiguration und gleiche Tool-Versionen ergeben ein byte-identisches "
            "Report-JSON. Zeit ist das Commit-Datum von HEAD, Zufall ist fest geseedet."
        ),
        "security_promise": (
            "Es wurde kein Code des analysierten Repositorys ausgeführt: keine Builds, Tests, Installationen, Hooks "
            "oder Skripte – nur eigene, gepinnte Werkzeuge in einem gehärteten Container."
        ),
        "not_iso": "zusätzlich, nicht Teil von ISO/IEC 25010",
        "drift_since": "03/2025",
    },
    "en": {
        "verdict": (
            "Overall grade {{ grade }} ({{ label }}){% if capped %}, capped by {{ capped }}{% endif %}: "
            "{% if weakest %}weakest is {{ weakest }}{% else %}no dimension could be rated{% endif %}"
            "{% if top %}, tackle first: {{ top }}{% endif %}."
        ),
        "dimension": (
            "{% if grade %}{{ name }}: grade {{ grade }}{% if metric %}, driven by {{ metric }}"
            "{% if value is not none %} ({{ value }}){% endif %}{% endif %}.{% else %}{{ name }} is not rated"
            "{% if missing %} – missing {{ missing }}{% endif %}.{% endif %}"
            "{% if confidence < 1 and grade %} Confidence {{ confidence | pct(0) }}.{% endif %}"
        ),
        "critical": "Critical: {{ items }}.",
        "status": "All dimensions are at least satisfactory: {{ items }}.",
        "first": "Tackle first: {{ items }}.",
        "calibration": (
            "The hotspot metric is backed by the history: the top-10 hotspots had {{ lift | num(1) }}× as many bug "
            "fixes as the average (precision@10 {{ precision | pct(0) }})."
        ),
        "calibration_weak": (
            "The hotspot metric could not be confirmed by the history (lift {{ lift | num(1) }}); hotspots are a weak "
            "signal here."
        ),
        "scope": (
            "Basis: {{ findings }} grouped findings; rating confidence {{ confidence | pct(0) }}"
            "{% if stubbed %}, {{ stubbed }} inputs from placeholders{% endif %}."
        ),
        "plan": "{{ statement }}",
        "drift": "Since the cutoff, {{ bad }} metrics got worse and {{ good }} improved.",
        "calibration_none": "Not enough history to calibrate the hotspot metric.",
        "top_title": "Tackle first",
        "plan_title": "Measure plan",
        "calibration_title": "Calibration",
        "drift_title": "History",
        "verdict_title": "Verdict",
        "determinism": (
            "Same commit, same configuration and same tool versions yield a byte-identical report JSON. Time is the "
            "HEAD commit date, randomness is seeded."
        ),
        "security_promise": (
            "No code of the analysed repository was executed: no builds, tests, installs, hooks or scripts – only "
            "our own pinned tools in a hardened container."
        ),
        "not_iso": "additional, not part of ISO/IEC 25010",
        "drift_since": "03/2025",
    },
}

_ENV = template_environment()


def locale_of(locale: str) -> str:
    return locale if locale in BLOCKS else "de"


def text(locale: str, block: str, **variables: Any) -> str:
    template = BLOCKS[locale_of(locale)][block]
    return _ENV.from_string(template).render(**variables).strip()


def dimension_label(locale: str, dimension: Dimension) -> str:
    return DIMENSION_LABELS[locale_of(locale)][dimension]


def grade_label(locale: str, grade: Grade) -> str:
    return GRADE_LABELS[locale_of(locale)][grade]


def join(locale: str, items: list[str]) -> str:
    last = " und " if locale_of(locale) == "de" else " and "
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + last + items[-1]


def fmt_value(value: float | None, unit: str | None) -> str | None:
    if value is None:
        return None
    if unit == "ratio":
        return f"{value * 100:.0f} %"
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


__all__ = [
    "dimension_label",
    "fmt_value",
    "grade_label",
    "join",
    "locale_of",
    "text",
]
