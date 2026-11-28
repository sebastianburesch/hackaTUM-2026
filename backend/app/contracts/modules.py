"""Module map (Abschnitt 5.2) and the binding list of finding rule IDs (Abschnitt 25)."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ModuleSpec:
    id: str
    name: str
    kind: Literal["backbone", "backend", "export", "frontend", "ops"]
    package: str | None
    """Python package of the module's steps (``app.steps.<x>``) or other owned root."""
    section: str
    """Section of IMPLEMENTATION_GUIDE_V2.md with the module's profile."""


MODULES: tuple[ModuleSpec, ...] = (
    ModuleSpec("backbone", "Backbone", "backbone", "app.steps.core", "7–21"),
    ModuleSpec("be-01", "Repository & history", "backend", "app.steps.repository", "23"),
    ModuleSpec("be-02", "Universal & broad analysis", "backend", "app.steps.parse_core", "23"),
    ModuleSpec("be-03", "Language Java", "backend", "app.steps.lang_java", "23"),
    ModuleSpec("be-04", "Language TypeScript/JavaScript", "backend", "app.steps.lang_typescript", "23"),
    ModuleSpec("be-05", "Language Python", "backend", "app.steps.lang_python", "23"),
    ModuleSpec("be-06", "Language Go", "backend", "app.steps.lang_go", "23"),
    ModuleSpec("be-07", "Language Kotlin", "backend", "app.steps.lang_kotlin", "23"),
    ModuleSpec("be-08", "Dependencies", "backend", "app.steps.dependencies", "23"),
    ModuleSpec("be-09", "Model & modules", "backend", "app.steps.model", "24"),
    ModuleSpec("be-10", "Architecture", "backend", "app.steps.architecture", "24"),
    ModuleSpec("be-11", "Structure", "backend", "app.steps.structure", "24"),
    ModuleSpec("be-12", "Design", "backend", "app.steps.design", "24"),
    ModuleSpec("be-13", "Complexity & duplication", "backend", "app.steps.complexity", "24"),
    ModuleSpec("be-14", "Evolution", "backend", "app.steps.evolution", "24"),
    ModuleSpec("be-15", "Knowledge & team", "backend", "app.steps.knowledge", "24"),
    ModuleSpec("be-16", "Quality & maintenance", "backend", "app.steps.quality", "24"),
    ModuleSpec("be-17", "Tests", "backend", "app.steps.testing", "24"),
    ModuleSpec("be-18", "Security", "backend", "app.steps.security", "24"),
    ModuleSpec("be-19", "Contracts & data flow", "backend", "app.steps.contracts_flow", "24"),
    ModuleSpec("be-20", "Visualization", "backend", "app.steps.visualize", "24"),
    ModuleSpec("be-21", "Scoring", "backend", "app.steps.grading", "26"),
    ModuleSpec("be-22", "Simulation (finding impact)", "backend", "app.steps.simulation", "26"),
    ModuleSpec("be-23", "LLM layer", "backend", "app.steps.judge", "26"),
    ModuleSpec("be-24", "Explain & Report", "backend", "app.steps.explain", "26"),
    ModuleSpec("be-25", "Timeline & Drift", "backend", "app.steps.timeline", "26"),
    ModuleSpec("be-26", "Comparison", "backend", "app.comparison", "26"),
    ModuleSpec("be-27", "System (Multi-Repo)", "backend", "app.steps.system", "26"),
    ModuleSpec("ex-01", "PowerPoint", "export", "app.renderers.pptx", "27"),
    ModuleSpec("ex-02", "SARIF", "export", "app.renderers.sarif", "27"),
    ModuleSpec("ex-03", "Quality report", "export", "app.renderers.report", "27"),
    ModuleSpec("ex-04", "VS Code extension", "export", None, "27"),
    ModuleSpec("fe-01", "Projects & run", "frontend", None, "29"),
    ModuleSpec("fe-02", "Overview", "frontend", None, "29"),
    ModuleSpec("fe-03", "Architecture", "frontend", None, "29"),
    ModuleSpec("fe-04", "Hotspots", "frontend", None, "29"),
    ModuleSpec("fe-05", "Quality & testing", "frontend", None, "29"),
    ModuleSpec("fe-06", "Vulnerabilities", "frontend", None, "29"),
    ModuleSpec("fe-07", "Team", "frontend", None, "29"),
    ModuleSpec("fe-10", "Compare", "frontend", None, "29"),
    ModuleSpec("fe-11", "Settings & AI cost", "frontend", None, "29"),
    ModuleSpec("fe-12", "Findings & actions, drawer, code & IDE", "frontend", None, "29"),
    ModuleSpec("fe-14", "Data flow & impact", "frontend", None, "29"),
    ModuleSpec("fe-15", "System view", "frontend", None, "29"),
    ModuleSpec("fe-17", "Dependencies", "frontend", None, "29"),
    ModuleSpec("ops-01", "Benchmark, Precompute, Performance", "ops", None, "31"),
)

MODULE_IDS: frozenset[str] = frozenset(m.id for m in MODULES)
MODULE_BY_PACKAGE: dict[str, str] = {m.package: m.id for m in MODULES if m.package}


RULE_OWNERS: dict[str, str] = {
    **{f"ARCH-00{i}": "be-11" for i in (1, 2, 4, 5, 6, 8)},
    "ARCH-003": "be-10",
    "ARCH-007": "be-10",
    "ARCH-009": "be-12",
    "DES-001": "be-12",
    "DES-002": "be-12",
    "DES-003": "be-12",
    "CPX-001": "be-13",
    "CPX-002": "be-13",
    "CPX-003": "be-13",
    "DUP-001": "be-13",
    "EVO-001": "be-14",
    "EVO-002": "be-14",
    "EVO-003": "be-14",
    "EVO-004": "be-14",
    "EVO-005": "be-11",
    "EVO-006": "be-14",
    "KNO-001": "be-15",
    "KNO-002": "be-15",
    "KNO-003": "be-15",
    "KNO-004": "be-15",
    "TST-001": "be-17",
    "TST-002": "be-17",
    "TST-003": "be-14",
    "STD-001": "be-16",
    "STD-002": "be-16",
    "STD-003": "be-16",
    "PAT-001": "be-16",
    "MNT-001": "be-16",
    "DEP-001": "be-08",
    "LIC-001": "be-08",
    "SEC-001": "be-18",
    "SEC-002": "be-18",
    "SEC-003": "be-18",
    "SEC-004": "be-18",
    "SEC-005": "be-18",
    "CON-001": "be-19",
    "CON-002": "be-19",
    "CON-003": "be-19",
    "SYS-001": "be-27",
    "SYS-002": "be-27",
    "SYS-003": "be-27",
    "SYS-004": "be-27",
    "SYS-005": "be-27",
}
"""Binding rule ID list (Abschnitt 25). New IDs only via CCR (``docs/contracts/``)."""

BINDING_RULE_IDS: frozenset[str] = frozenset(RULE_OWNERS)

SHARED_RULE_EMITTERS: dict[str, frozenset[str]] = {
    "CON-002": frozenset({"be-27"}),
}
"""Rules another module may emit as well: BE-27 reports orphaned endpoints per repo as a CON-002 group with
``scope=system`` (BE-27 profile)."""

CATALOG_FILE_OF_MODULE: dict[str, str] = {
    "be-08": "dependencies.yaml",
    "be-10": "architecture.yaml",
    "be-11": "structure.yaml",
    "be-12": "design.yaml",
    "be-13": "complexity.yaml",
    "be-14": "evolution.yaml",
    "be-15": "knowledge.yaml",
    "be-16": "quality.yaml",
    "be-17": "testing.yaml",
    "be-18": "security.yaml",
    "be-19": "contracts.yaml",
    "be-27": "system.yaml",
}
"""``rules/catalog/<file>`` owned by each module (Abschnitt 13.6)."""
