"""System view across repository boundaries (Abschnitt 3.3, BE-27)."""

from enum import StrEnum

from pydantic import Field

from app.domain.models.common import CodeSpan, Grade, Model, NonEmptyStr

MAX_ITEMS_PER_CONNECTION = 300


class ConnectionKind(StrEnum):
    HTTP = "http"
    LIBRARY = "library"
    MESSAGING = "messaging"
    PROTO = "proto"
    INFRA = "infra"
    CO_CHANGE = "co_change"


class SystemRepo(Model):
    key: NonEmptyStr
    """Repository key (``backend``) or sub-system name in a monorepo."""
    entity_id: NonEmptyStr
    role: str | None = None
    grade: Grade | None = None
    code_lines: int = Field(default=0, ge=0)
    is_subsystem: bool = False


class ConnectionItem(Model):
    label: NonEmptyStr
    """E.g. ``GET /api/owners/{}`` or ``org.x:shared-lib``."""
    source: CodeSpan | None = None
    target: CodeSpan | None = None
    status: str = "ok"
    """E.g. ``ok``, ``broken``, ``version_drift``, ``divergent``."""


class SystemConnection(Model):
    kind: ConnectionKind
    source_repo: NonEmptyStr
    target_repo: NonEmptyStr
    count: int = Field(ge=0)
    items: tuple[ConnectionItem, ...] = Field(max_length=MAX_ITEMS_PER_CONNECTION)


class SystemGraph(Model):
    """Artifact ``system.graph``. Repos sorted by key."""

    repos: tuple[SystemRepo, ...]
    connections: tuple[SystemConnection, ...]
    missing_repos: tuple[str, ...] = ()
    """Repo keys whose analysis failed (the system analysis runs with ≥ 2 successful repos)."""
