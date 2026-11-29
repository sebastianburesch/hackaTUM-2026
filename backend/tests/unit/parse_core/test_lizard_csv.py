"""Artemis regression: lizard writes a function's full signature into its CSV; a minified bundle produced a field larger
than Python's default csv limit (131072) and the whole analysis failed in ``parse.complexity``."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.domain.models.inventory import FileClass, InventoryFile
from app.steps.parse_core import steps
from app.steps.parse_core.steps import LONG_NAME_LIMIT, lizard_rows


def test_huge_lizard_field_is_read_and_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    huge = "bundle(" + "a, " * 80_000 + ")"  # ~240 KB, far above the default limit
    csv_text = f'12,3,40,2,15,"bundle@1-15@sources/app.js","sources/app.js","bundle","{huge}",1,15\n'
    monkeypatch.setattr(steps, "output", lambda ctx, tool, args: csv_text.encode())
    entry = InventoryFile(
        path="web/app.js", blob="b" * 40, size=1, language="javascript", file_class=FileClass.SOURCE
    )
    rows = lizard_rows(SimpleNamespace(scratch=tmp_path), {"app.js": entry})  # type: ignore[arg-type]
    assert len(rows) == 1
    assert rows[0].path == "web/app.js" and rows[0].ccn == 3 and rows[0].nloc == 12
    assert len(rows[0].long_name) == LONG_NAME_LIMIT and rows[0].long_name.endswith("…")
