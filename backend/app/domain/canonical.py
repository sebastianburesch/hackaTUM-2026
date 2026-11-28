"""Canonical serialization (Abschnitt 9.4/9.5): same input → byte-identical output.

- floats are rounded *half up* to 6 decimals (identical to ``frontend/src/lib/rounding.ts``)
- keys sorted, UTF-8, no NaN/Infinity
- gzip with fixed ``mtime=0``
"""

import gzip
import hashlib
import math
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import orjson
from pydantic import BaseModel

FLOAT_DIGITS = 6
_QUANTUM = Decimal(1).scaleb(-FLOAT_DIGITS)


def round_half_up(value: float, digits: int = FLOAT_DIGITS) -> float:
    """Round half away from zero on the *decimal* representation (``repr``), not on the binary value.

    ``round_half_up(0.0000005) == 0.000001`` while Python's ``round`` would give ``0.0``. Negative zero is
    normalized to ``0.0``.
    """
    if not math.isfinite(value):
        raise ValueError(f"non-finite float cannot be serialized: {value!r}")
    quantum = _QUANTUM if digits == FLOAT_DIGITS else Decimal(1).scaleb(-digits)
    rounded = float(Decimal(repr(value)).quantize(quantum, rounding=ROUND_HALF_UP))
    return 0.0 if rounded == 0 else rounded


def normalize(value: Any) -> Any:
    """Recursively round floats and convert tuples to lists (JSON-ready structures only)."""
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return round_half_up(value)
    if isinstance(value, Mapping):
        return {str(k): normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(v) for v in value]
    raise TypeError(f"not JSON-serializable in canonical form: {type(value).__name__}")


def to_jsonable(model: BaseModel, *, by_alias: bool = False) -> Any:
    return normalize(model.model_dump(mode="json", by_alias=by_alias))


def canonical_json(value: BaseModel | Mapping[str, Any] | list[Any], *, by_alias: bool = False) -> bytes:
    data = to_jsonable(value, by_alias=by_alias) if isinstance(value, BaseModel) else normalize(value)
    return orjson.dumps(data, option=orjson.OPT_SORT_KEYS)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_hash(value: BaseModel | Mapping[str, Any] | list[Any]) -> str:
    return sha256_bytes(canonical_json(value))


def gzip_deterministic(data: bytes) -> bytes:
    return gzip.compress(data, compresslevel=6, mtime=0)
