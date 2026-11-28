"""Runtime settings from environment variables (Abschnitt 19.5). Secrets are never logged (``__repr__``
redacts them)."""

import os
from dataclasses import dataclass, field, fields
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
_SECRET_FIELDS = frozenset(
    {"postgres_password", "api_token", "llm_api_key", "github_token", "gitlab_token", "database_url"}
)


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    value = os.environ.get(name)
    return default if value is None or not value.strip() else int(value)


def _float(name: str, default: float) -> float:
    value = os.environ.get(name)
    return default if value is None or not value.strip() else float(value)


def _str(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return default if value is None or value == "" else value


@dataclass(frozen=True)
class Settings:
    database_url: str | None = None
    """``postgresql+psycopg://…``; ``None`` = in-memory metadata (tests/dev only)."""
    data_dir: Path = Path("/data")
    rules_dir: Path = BACKEND_DIR / "rules"
    pipeline_config: Path = BACKEND_DIR / "pipeline.yaml"
    fixtures_dir: Path = BACKEND_DIR / "tests" / "fixtures" / "artifacts"
    tool_registry: Path | None = None
    tool_scratch_dir: Path | None = None
    """HOME/TMPDIR of tool processes; must be writable (``/tmp`` tmpfs in the read-only worker container)."""
    git_hardening_dir: Path | None = None
    allowed_git_hosts: frozenset[str] = frozenset({"github.com", "gitlab.com"})
    repo_cache_ttl_days: int = 7
    ephemeral_mode: bool = False
    offline_mode: bool = False
    max_repo_size_gb: float = 5.0
    max_repos_per_project: int = 10
    max_files_per_snapshot: int = 200_000
    job_timeout_min: int = 90
    api_token: str | None = None
    cors_origins: tuple[str, ...] = ("http://localhost:5173", "http://localhost:8080")
    report_locale: str = "de"
    llm_provider: str = "none"
    llm_model: str | None = None
    llm_model_cheap: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_daily_budget_eur: float = 150.0
    llm_analysis_token_budget: int = 25_000
    llm_price_input_per_mtok_eur: float = 0.0
    llm_price_output_per_mtok_eur: float = 0.0
    github_token: str | None = None
    gitlab_token: str | None = None
    public_base_url: str | None = None
    """Absolute URL of the web UI (e.g. https://reposcope.example); used for links in exports (CCR-0131)."""
    allow_local_sources: bool = False
    """Tests only: jobs may clone from a local fixture path (file protocol enabled for that clone only)."""
    local_source_roots: tuple[Path, ...] = ()
    """Directories local sources may come from (added to the ToolRunner roots only with ``allow_local_sources``)."""
    pipeline_stub_fixture: str | None = None
    pipeline_stub_fixture_system: str | None = None
    worker_id: str | None = None
    heartbeat_interval_s: int = 10
    reaper_interval_s: int = 30
    stale_after_s: int = 90
    poll_interval_s: float = 5.0
    log_level: str = "INFO"
    http_proxy: dict[str, str] = field(default_factory=dict)

    @property
    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"

    @property
    def repo_cache_dir(self) -> Path:
        return self.data_dir / "repo-cache"

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def tool_scratch(self) -> Path:
        return self.tool_scratch_dir or self.data_dir / "tool-scratch"

    @property
    def blob_cache_dir(self) -> Path:
        return self.data_dir / "repo-cache" / "parse-cache"

    @property
    def psycopg_dsn(self) -> str | None:
        if self.database_url is None:
            return None
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def __repr__(self) -> str:
        parts = []
        for f in fields(self):
            value = getattr(self, f.name)
            parts.append(f"{f.name}={'***' if f.name in _SECRET_FIELDS and value else value!r}")
        return f"Settings({', '.join(parts)})"


def load_settings() -> Settings:
    proxies = {k: v for k in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY") if (v := os.environ.get(k))}
    hosts = _str("ALLOWED_GIT_HOSTS", "github.com,gitlab.com") or ""
    cors = _str("CORS_ORIGINS", "http://localhost:5173,http://localhost:8080") or ""
    registry = _str("TOOL_REGISTRY")
    scratch = _str("TOOL_SCRATCH_DIR")
    hardening = _str("GIT_HARDENING_DIR")
    return Settings(
        database_url=_str("DATABASE_URL"),
        data_dir=Path(_str("DATA_DIR", "/data") or "/data"),
        rules_dir=Path(_str("RULES_DIR", str(BACKEND_DIR / "rules")) or ""),
        pipeline_config=Path(_str("PIPELINE_CONFIG", str(BACKEND_DIR / "pipeline.yaml")) or ""),
        fixtures_dir=Path(_str("FIXTURES_DIR", str(BACKEND_DIR / "tests" / "fixtures" / "artifacts")) or ""),
        tool_registry=Path(registry) if registry else None,
        tool_scratch_dir=Path(scratch) if scratch else None,
        git_hardening_dir=Path(hardening) if hardening else None,
        allowed_git_hosts=frozenset(h.strip().lower() for h in hosts.split(",") if h.strip()),
        repo_cache_ttl_days=_int("REPO_CACHE_TTL_DAYS", 7),
        ephemeral_mode=_bool("EPHEMERAL_MODE", False),
        offline_mode=_bool("OFFLINE_MODE", False),
        max_repo_size_gb=_float("MAX_REPO_SIZE_GB", 5.0),
        max_repos_per_project=_int("MAX_REPOS_PER_PROJECT", 10),
        max_files_per_snapshot=_int("MAX_FILES_PER_SNAPSHOT", 200_000),
        job_timeout_min=_int("JOB_TIMEOUT_MIN", 90),
        api_token=_str("API_TOKEN"),
        cors_origins=tuple(o.strip() for o in cors.split(",") if o.strip()),
        report_locale=_str("REPORT_LOCALE", "de") or "de",
        llm_provider=_str("LLM_PROVIDER", "none") or "none",
        llm_model=_str("LLM_MODEL"),
        llm_model_cheap=_str("LLM_MODEL_CHEAP"),
        llm_api_key=_str("LLM_API_KEY"),
        llm_base_url=_str("LLM_BASE_URL"),
        llm_daily_budget_eur=_float("LLM_DAILY_BUDGET_EUR", 150.0),
        llm_analysis_token_budget=_int("LLM_ANALYSIS_TOKEN_BUDGET", 25_000),
        llm_price_input_per_mtok_eur=_float("LLM_PRICE_INPUT_PER_MTOK_EUR", 0.0),
        llm_price_output_per_mtok_eur=_float("LLM_PRICE_OUTPUT_PER_MTOK_EUR", 0.0),
        github_token=_str("GITHUB_TOKEN"),
        gitlab_token=_str("GITLAB_TOKEN"),
        public_base_url=_str("PUBLIC_BASE_URL"),
        allow_local_sources=_bool("ALLOW_LOCAL_SOURCES", False),
        local_source_roots=tuple(Path(x) for x in (_str("LOCAL_SOURCE_ROOTS", "") or "").split(",") if x),
        pipeline_stub_fixture=_str("PIPELINE_STUB_FIXTURE"),
        pipeline_stub_fixture_system=_str("PIPELINE_STUB_FIXTURE_SYSTEM"),
        worker_id=_str("WORKER_ID"),
        log_level=_str("LOG_LEVEL", "INFO") or "INFO",
        http_proxy=proxies,
    )
