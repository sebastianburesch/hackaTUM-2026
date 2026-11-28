"""Text blocks of BE-22 (measure titles, rationale, assumptions) of the internal impact model.

Jinja2 with ``StrictUndefined`` (``app.pipeline.rules.template_environment``). Like BE-24, the blocks live in the
step package (steps have no template loader); a text change bumps the step version. Wording rule (Abschnitt 2.5):
simulated effects are always "expected impact (simulation)".
"""

from app.domain.models.findings import Finding
from app.domain.models.measures import MeasureType
from app.domain.simulation.measures import Texts
from app.pipeline.rules import template_environment

T = MeasureType

TITLES: dict[MeasureType, str] = {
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
}

RATIONALE: dict[MeasureType, str] = {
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
}

ASSUMPTIONS: dict[MeasureType, tuple[str, ...]] = {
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
}


def measure_texts() -> Texts:
    env = template_environment()

    def title(mtype: MeasureType, subject: str) -> str:
        return env.from_string(TITLES[mtype]).render(subject=subject)

    def rationale(mtype: MeasureType, finding: Finding) -> str:
        return RATIONALE[mtype]

    def assumptions(mtype: MeasureType) -> tuple[str, ...]:
        return ASSUMPTIONS[mtype]

    return Texts(title=title, rationale=rationale, assumptions=assumptions)
