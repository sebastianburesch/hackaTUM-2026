"""Design tokens for the deck. Colours come ONLY from ``pptx-theme.json`` (never from code, Abschnitt 17.5).

A token that is missing (e.g. ``make tokens`` not run) yields ``None``: the shape then keeps the template's
theme colour instead of a hard-coded fallback.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

# Font sizes in pt per role, derived from the token text sizes (px → pt 1:1 on a 13.33" slide reads like the UI).
_SIZE_ROLES: Mapping[str, tuple[str, float, float]] = {
    # role: (token, factor, default)
    "title": ("h1", 1.0, 28.0),
    "subtitle": ("h2", 1.0, 20.0),
    "heading": ("h3", 1.0, 16.0),
    "body": ("body", 1.0, 14.0),
    "small": ("small", 1.0, 13.0),
    "caption": ("caption", 1.0, 12.0),
    "code": ("caption", 0.9, 11.0),
    "kpi": ("kpi", 1.0, 30.0),
    "hero": ("display", 3.0, 96.0),
}


@dataclass(frozen=True)
class DeckTheme:
    colors: Mapping[str, str] = field(default_factory=dict)
    font_sans: str | None = None
    font_mono: str | None = None
    sizes: Mapping[str, float] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, theme: Mapping[str, object]) -> "DeckTheme":
        colors = theme.get("colors")
        fonts = theme.get("fonts")
        sizes = theme.get("sizes")
        return cls(
            colors={str(k): str(v) for k, v in colors.items()} if isinstance(colors, Mapping) else {},
            font_sans=str(fonts["sans"]) if isinstance(fonts, Mapping) and fonts.get("sans") else None,
            font_mono=str(fonts["mono"]) if isinstance(fonts, Mapping) and fonts.get("mono") else None,
            sizes={str(k): float(v) for k, v in sizes.items() if isinstance(v, int | float)}
            if isinstance(sizes, Mapping)
            else {},
        )

    def hex(self, token: str) -> str | None:
        """``RRGGBB`` without ``#`` (python-pptx format) or ``None``."""
        value = self.colors.get(token)
        if not value:
            return None
        value = value.lstrip("#")
        return value[:6].upper() if len(value) >= 6 else None

    def size(self, role: str) -> float:
        token, factor, default = _SIZE_ROLES[role]
        value = self.sizes.get(token)
        return round(value * factor, 1) if value else default

    def score_token(self, score: float | None, background: bool = False) -> str:
        """Colour token of a 0–100 score: good (≥ 70), fair (≥ 50), poor (same bands as the UI)."""
        if background:
            # Like the score badges of the UI: neutral card surface, the band is carried by the text colour.
            return "surface-subtle"
        if score is None:
            return "drift-neutral"
        return "grade-a" if score >= 70 else "grade-c" if score >= 50 else "grade-e"
