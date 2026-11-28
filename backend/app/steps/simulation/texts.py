"""Text blocks of BE-22 (measure titles, rationale, assumptions, plan statement), per locale.

Jinja2 with ``StrictUndefined`` (``app.pipeline.rules.template_environment``). Like BE-24, the blocks live in the
step package (steps have no template loader); a text change bumps the step version. Wording rule (Abschnitt 2.5):
simulated effects are always "erwartete Wirkung (Simulation)".
"""

from app.domain.models.findings import Finding
from app.domain.models.measures import MeasureType
from app.domain.simulation.measures import Texts
from app.domain.simulation.planner import PlanTexts
from app.pipeline.rules import template_environment

T = MeasureType

TITLES: dict[str, dict[MeasureType, str]] = {
    "de": {
        T.BREAK_CYCLE: "Zyklus auflösen: {{ subject }}",
        T.FIX_VIOLATION: "Architekturverstoß beheben: {{ subject }}",
        T.ROUTE_VIA_API: "Über die Modul-API zugreifen: {{ subject }}",
        T.SPLIT_CLASS: "Klasse aufteilen: {{ subject }}",
        T.REDUCE_COMPLEXITY: "Komplexität reduzieren: {{ subject }}",
        T.REMOVE_DUPLICATION: "Duplikat entfernen: {{ subject }}",
        T.UPGRADE_DEPENDENCY: "Abhängigkeit aktualisieren: {{ subject }}",
        T.REMOVE_SECRET: "Secret entfernen und rotieren: {{ subject }}",
        T.SHARE_KNOWLEDGE: "Wissen verteilen: {{ subject }}",
        T.ADD_TESTS: "Tests ergänzen: {{ subject }}",
    },
    "en": {
        T.BREAK_CYCLE: "Break the cycle: {{ subject }}",
        T.FIX_VIOLATION: "Fix the architecture violation: {{ subject }}",
        T.ROUTE_VIA_API: "Access through the module API: {{ subject }}",
        T.SPLIT_CLASS: "Split the class: {{ subject }}",
        T.REDUCE_COMPLEXITY: "Reduce complexity: {{ subject }}",
        T.REMOVE_DUPLICATION: "Remove the duplicate: {{ subject }}",
        T.UPGRADE_DEPENDENCY: "Upgrade the dependency: {{ subject }}",
        T.REMOVE_SECRET: "Remove and rotate the secret: {{ subject }}",
        T.SHARE_KNOWLEDGE: "Share knowledge: {{ subject }}",
        T.ADD_TESTS: "Add tests: {{ subject }}",
    },
}

RATIONALE: dict[str, dict[MeasureType, str]] = {
    "de": {
        T.BREAK_CYCLE: "Die Kanten aus dem gewichteten Minimum Feedback Arc Set werden umgekehrt; danach wird mit "
        "derselben Bewertungsfunktion neu gerechnet (erwartete Wirkung, Simulation).",
        T.FIX_VIOLATION: "Die verletzenden Abhängigkeiten werden entfernt bzw. über eine erlaubte Rolle umgeleitet.",
        T.ROUTE_VIA_API: "Die Direktzugriffe werden über die öffentliche Modul-API umgeleitet.",
        T.SPLIT_CLASS: "Die Klasse wird entlang ihrer LCOM4-Komponenten aufgeteilt; Komplexität und Kopplung "
        "verteilen sich auf die neuen Klassen.",
        T.REDUCE_COMPLEXITY: "Die Funktion wird in Einheiten mit CC ≤ 10 zerlegt; die Codezeilen bleiben erhalten.",
        T.REMOVE_DUPLICATION: "Alle Klon-Instanzen bis auf eine entfallen; die Codemenge sinkt entsprechend.",
        T.UPGRADE_DEPENDENCY: "Die Version wird auf die kleinste behobene Version gesetzt, die laut Datenstand "
        "selbst keine bekannte Schwachstelle hat.",
        T.REMOVE_SECRET: "Das Secret wird entfernt, rotiert und aus der Historie bereinigt.",
        T.SHARE_KNOWLEDGE: "Für die Dateien des Moduls wird ein zweiter Autor (DOA) simuliert.",
        T.ADD_TESTS: "Für die betroffenen Dateien wird eine direkte Testreferenz simuliert.",
    },
    "en": {
        T.BREAK_CYCLE: "The edges of the weighted minimum feedback arc set are inverted; the model is re-scored "
        "with the same grading function (expected impact, simulation).",
        T.FIX_VIOLATION: "The violating dependencies are removed or routed through an allowed role.",
        T.ROUTE_VIA_API: "The direct accesses are routed through the public module API.",
        T.SPLIT_CLASS: "The class is split along its LCOM4 components; complexity and coupling are distributed.",
        T.REDUCE_COMPLEXITY: "The function is decomposed into units with CC ≤ 10; lines of code stay the same.",
        T.REMOVE_DUPLICATION: "All clone instances but one are removed; the code size shrinks accordingly.",
        T.UPGRADE_DEPENDENCY: "The version is set to the smallest fixed version that has no known vulnerability "
        "itself according to the data snapshot.",
        T.REMOVE_SECRET: "The secret is removed, rotated and purged from the history.",
        T.SHARE_KNOWLEDGE: "A second author (DOA) is simulated for the module's files.",
        T.ADD_TESTS: "A direct test reference is simulated for the affected files.",
    },
}

ASSUMPTIONS: dict[str, dict[MeasureType, tuple[str, ...]]] = {
    "de": {
        T.BREAK_CYCLE: (
            "Die Abhängigkeit wird per Dependency Inversion umgekehrt, die Funktion bleibt erhalten.",
        ),
        T.FIX_VIOLATION: ("Die Abhängigkeit wird umgekehrt oder umgeleitet, die Funktion bleibt erhalten.",),
        T.ROUTE_VIA_API: ("Die Modul-API deckt den Bedarf ab.",),
        T.SPLIT_CLASS: ("Methoden wandern ohne Logikänderung.",),
        T.REDUCE_COMPLEXITY: ("Extract Method (Fowler): Logik bleibt unverändert.",),
        T.REMOVE_DUPLICATION: ("Extract Function bzw. gemeinsames Modul.",),
        T.UPGRADE_DEPENDENCY: ("Keine Breaking Changes – Risiko: das Upgrade kann Anpassungen erfordern.",),
        T.REMOVE_SECRET: ("Rotation und Bereinigung der Historie.",),
        T.SHARE_KNOWLEDGE: ("Pairing bzw. Reviews durch eine zweite Person.",),
        T.ADD_TESTS: ("Der Test referenziert die Datei direkt.",),
    },
    "en": {
        T.BREAK_CYCLE: ("The dependency is inverted via Dependency Inversion; functionality is preserved.",),
        T.FIX_VIOLATION: ("The dependency is inverted or rerouted; functionality is preserved.",),
        T.ROUTE_VIA_API: ("The module API covers the need.",),
        T.SPLIT_CLASS: ("Methods move without logic changes.",),
        T.REDUCE_COMPLEXITY: ("Extract Method (Fowler): logic stays unchanged.",),
        T.REMOVE_DUPLICATION: ("Extract Function or a shared module.",),
        T.UPGRADE_DEPENDENCY: ("No breaking changes – risk: the upgrade may require adjustments.",),
        T.REMOVE_SECRET: ("Rotation and history cleanup.",),
        T.SHARE_KNOWLEDGE: ("Pairing or reviews by a second person.",),
        T.ADD_TESTS: ("The test references the file directly.",),
    },
}

PLAN: dict[str, dict[str, str]] = {
    "de": {
        "statement": (
            "Mit Maßnahme{% if n > 1 %}n 1–{{ n }}{% else %} 1{% endif %}: "
            "{% if start != end %}{{ start }} → {{ end }}{% else %}{{ start }} ({{ '%+d' % delta }}){% endif %}"
            " (erwartete Wirkung, Simulation)"
        ),
        "empty": "Keine Maßnahme verbessert die Gesamtnote messbar (Simulation).",
        "assumptions": (
            "Alle Wirkungen sind erwartete Wirkungen (Simulation): Jede Maßnahme transformiert das Analysemodell, "
            "danach wird mit derselben Bewertungsfunktion neu gerechnet. Die Annahmen stehen je Maßnahme im "
            "„Warum?“-Panel; der Aufwand ist eine Projektheuristik (S/M/L)."
        ),
    },
    "en": {
        "statement": (
            "With measure{% if n > 1 %}s 1–{{ n }}{% else %} 1{% endif %}: "
            "{% if start != end %}{{ start }} → {{ end }}{% else %}{{ start }} ({{ '%+d' % delta }}){% endif %}"
            " (expected impact, simulation)"
        ),
        "empty": "No measure improves the overall grade measurably (simulation).",
        "assumptions": (
            "All effects are expected effects (simulation): every measure transforms the analysis model, which is "
            "then re-scored with the same grading function. The assumptions are listed per measure in the "
            "“Why?” panel; effort is a project heuristic (S/M/L)."
        ),
    },
}


def _locale(locale: str) -> str:
    return locale if locale in TITLES else "de"


def measure_texts(locale: str) -> Texts:
    loc = _locale(locale)
    env = template_environment()

    def title(mtype: MeasureType, subject: str) -> str:
        return env.from_string(TITLES[loc][mtype]).render(subject=subject)

    def rationale(mtype: MeasureType, finding: Finding) -> str:
        return RATIONALE[loc][mtype]

    def assumptions(mtype: MeasureType) -> tuple[str, ...]:
        return ASSUMPTIONS[loc][mtype]

    return Texts(title=title, rationale=rationale, assumptions=assumptions)


def plan_texts(locale: str) -> PlanTexts:
    loc = _locale(locale)
    template = template_environment().from_string(PLAN[loc]["statement"])

    def statement(n: int, start: str, end: str, delta: int) -> str:
        return template.render(n=n, start=start, end=end, delta=delta)

    return PlanTexts(statement=statement, empty=PLAN[loc]["empty"])


def assumptions_note(locale: str) -> str:
    return PLAN[_locale(locale)]["assumptions"]
