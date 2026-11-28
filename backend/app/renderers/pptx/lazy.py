"""python-pptx is an optional dependency (``analysis`` extra, installed in the worker image only). It is imported
lazily – the API process can import the renderer registry without it – and typed as ``Any`` so the module
type-checks the same with and without the extra installed (its bundled hints are incomplete anyway)."""

from importlib import import_module
from typing import Any


def pptx_module(name: str) -> Any:
    return import_module(name)
