"""Route normalization entry point referenced in Abschnitt 11.4 (``domain/contracts.normalize_route``).
The implementation lives in ``app.domain.models.contracts`` together with the contract models."""

from app.domain.models.contracts import UNKNOWN_BASE, has_unknown_base, normalize_route, route_segments

__all__ = ["UNKNOWN_BASE", "has_unknown_base", "normalize_route", "route_segments"]
