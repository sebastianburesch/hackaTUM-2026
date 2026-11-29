"""The binding list of finding rule IDs (Abschnitt 25) with the module that owns each rule.

Used at runtime: ``FindingBuilder`` rejects a finding whose rule belongs to another module than the emitting
step's ``module_id``, and the rule catalog lint checks each rule's ``module`` against it.
"""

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
"""Binding rule ID list (Abschnitt 25) with the module that emits each rule."""

SHARED_RULE_EMITTERS: dict[str, frozenset[str]] = {
    "CON-002": frozenset({"be-27"}),
}
"""Rules another module may emit as well: BE-27 reports orphaned endpoints per repo as a CON-002 group with
``scope=system`` (BE-27 profile)."""
