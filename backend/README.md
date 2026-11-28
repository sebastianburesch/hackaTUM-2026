# RepoScope backend

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy Core/Alembic · Postgres 16 queue. See the root `README.md` and
`IMPLEMENTATION_GUIDE_V2.md` (Teil I) for the architecture; ADRs in `docs/decisions/`.

```bash
uv sync                                   # dependencies (uv.lock)
uv run pytest -q                          # tests (Postgres tests need DATABASE_URL)
uv run ruff check . && uv run mypy app scripts && uv run lint-imports
uv run uvicorn app.api.main:app --reload  # API (in-memory metadata without DATABASE_URL)
uv run python -m app.worker               # worker
uv run alembic upgrade head               # migrations (DATABASE_URL)
```

Layers (enforced by import-linter): `domain → contracts → ports → pipeline → steps`; `adapters` implement ports and
are wired only in `app/bootstrap.py`; `api` and `worker` use the bootstrap.
