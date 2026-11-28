"""CVSS v3.x base score from a vector string (FIRST CVSS v3.1 specification, section 7.1 and Appendix A
"Roundup"). CVSS v4 vectors are not computed (no closed formula; the advisory's severity label is used instead)."""

import math

WEIGHTS: dict[str, dict[str, float]] = {
    "AV": {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2},
    "AC": {"L": 0.77, "H": 0.44},
    "UI": {"N": 0.85, "R": 0.62},
    "C": {"H": 0.56, "L": 0.22, "N": 0.0},
    "I": {"H": 0.56, "L": 0.22, "N": 0.0},
    "A": {"H": 0.56, "L": 0.22, "N": 0.0},
}
PR_UNCHANGED = {"N": 0.85, "L": 0.62, "H": 0.27}
PR_CHANGED = {"N": 0.85, "L": 0.68, "H": 0.5}


def roundup(value: float) -> float:
    as_int = round(value * 100000)
    if as_int % 10000 == 0:
        return as_int / 100000.0
    return (math.floor(as_int / 10000) + 1) / 10.0


def base_score_v3(vector: str) -> float | None:
    """``CVSS:3.0/…`` or ``CVSS:3.1/…`` → base score, ``None`` if the vector is not a complete v3 vector."""
    parts = vector.strip().split("/")
    if not parts or parts[0] not in ("CVSS:3.0", "CVSS:3.1"):
        return None
    metrics = dict(part.split(":", 1) for part in parts[1:] if ":" in part)
    try:
        changed = metrics["S"] == "C"
        if metrics["S"] not in ("U", "C"):
            return None
        iss = 1 - (
            (1 - WEIGHTS["C"][metrics["C"]])
            * (1 - WEIGHTS["I"][metrics["I"]])
            * (1 - WEIGHTS["A"][metrics["A"]])
        )
        privileges = (PR_CHANGED if changed else PR_UNCHANGED)[metrics["PR"]]
        exploitability = (
            8.22
            * WEIGHTS["AV"][metrics["AV"]]
            * WEIGHTS["AC"][metrics["AC"]]
            * privileges
            * WEIGHTS["UI"][metrics["UI"]]
        )
    except KeyError:
        return None
    impact = 7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15 if changed else 6.42 * iss
    if impact <= 0:
        return 0.0
    total = 1.08 * (impact + exploitability) if changed else impact + exploitability
    return roundup(min(total, 10.0))
