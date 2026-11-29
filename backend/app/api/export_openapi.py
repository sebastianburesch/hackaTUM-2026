"""Write the OpenAPI schema (the API contract, Abschnitt 16.2) for ``make api-client``:
``python -m app.api.export_openapi <out.json>``."""

import json
import sys
import tempfile
from pathlib import Path

from app.api.main import create_app
from app.bootstrap import build_backend
from app.settings import Settings


def openapi_schema() -> dict[str, object]:
    with tempfile.TemporaryDirectory() as tmp:
        backend = build_backend(Settings(data_dir=Path(tmp)))
        return create_app(backend).openapi()


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("openapi.json")
    target.write_text(
        json.dumps(openapi_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
