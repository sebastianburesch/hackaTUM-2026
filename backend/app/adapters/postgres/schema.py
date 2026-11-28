"""Database schema (Abschnitt 10) as SQLAlchemy Core tables. The Alembic migrations in ``backend/migrations``
are the source of truth for the database; ``tests/contract/test_migrations.py`` checks both agree.
Modules never change the schema; they request tables via CCR."""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

metadata = MetaData()

ts = DateTime(timezone=True)


def _uuid_pk() -> Column[str]:
    return Column("id", UUID(as_uuid=False), primary_key=True, server_default=text("gen_random_uuid()"))


projects = Table(
    "projects",
    metadata,
    _uuid_pk(),
    Column("name", Text, nullable=False),
    Column("settings", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("archived", Boolean, nullable=False, server_default=text("false")),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    Column("updated_at", ts, nullable=False, server_default=text("now()")),
)

repositories = Table(
    "repositories",
    metadata,
    _uuid_pk(),
    Column("project_id", UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
    Column("key", Text, nullable=False),
    Column("repo_url", Text, nullable=False),
    Column("host", Text, nullable=False),
    Column("owner", Text, nullable=False),
    Column("repo", Text, nullable=False),
    Column("default_branch", Text),
    Column("role", Text, nullable=False, server_default=text("'other'")),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    UniqueConstraint("project_id", "key", name="uq_repositories_project_key"),
    UniqueConstraint("project_id", "repo_url", name="uq_repositories_project_url"),
    CheckConstraint(
        "role IN ('frontend','backend','library','service','monorepo','other')", name="ck_repositories_role"
    ),
)

analyses = Table(
    "analyses",
    metadata,
    _uuid_pk(),
    Column("project_id", UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
    Column("repository_id", UUID(as_uuid=False), ForeignKey("repositories.id", ondelete="CASCADE")),
    Column("kind", Text, nullable=False),
    Column("commit_sha", String(40)),
    Column("commit_date", ts),
    Column("ref", Text),
    Column("system_parts", JSONB),
    Column("system_key", String(64)),
    Column("config_hash", String(64), nullable=False),
    Column("pipeline_version", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'queued'")),
    Column("job_id", UUID(as_uuid=False)),
    Column("summary", JSONB),
    Column("coverage", JSONB),
    Column("tool_versions", JSONB),
    Column("data_snapshots", JSONB),
    Column("robustness", JSONB),
    Column("error", JSONB),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    Column("started_at", ts),
    Column("finished_at", ts),
    CheckConstraint("kind IN ('repo','system')", name="ck_analyses_kind"),
    CheckConstraint(
        "status IN ('queued','running','succeeded','failed','cancelled')", name="ck_analyses_status"
    ),
    Index(
        "uq_analyses_repo_sha_config",
        "repository_id",
        "commit_sha",
        "config_hash",
        unique=True,
        postgresql_where=text("kind = 'repo' AND status = 'succeeded'"),
    ),
    Index(
        "uq_analyses_system_key_config",
        "project_id",
        "system_key",
        "config_hash",
        unique=True,
        postgresql_where=text("kind = 'system' AND status = 'succeeded'"),
    ),
    Index("ix_analyses_project_created", "project_id", "created_at"),
)

jobs = Table(
    "jobs",
    metadata,
    _uuid_pk(),
    Column("type", Text, nullable=False),
    Column("payload", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("status", Text, nullable=False, server_default=text("'queued'")),
    Column("priority", Integer, nullable=False, server_default=text("0")),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("max_attempts", Integer, nullable=False, server_default=text("3")),
    Column("parent_id", UUID(as_uuid=False), ForeignKey("jobs.id", ondelete="CASCADE")),
    Column("worker_id", Text),
    Column("heartbeat_at", ts),
    Column("run_after", ts),
    Column("dedupe_key", Text),
    Column("result_ref", JSONB),
    Column("error", JSONB),
    Column("created_at", ts, nullable=False, server_default=text("clock_timestamp()")),
    Column("started_at", ts),
    Column("finished_at", ts),
    CheckConstraint(
        "status IN ('queued','running','succeeded','failed','cancel_requested','cancelled','deduplicated')",
        name="ck_jobs_status",
    ),
    Index(
        "uq_jobs_dedupe_active",
        "dedupe_key",
        unique=True,
        postgresql_where=text("status IN ('queued','running')"),
    ),
    Index("ix_jobs_claim", "status", text("priority DESC"), "created_at"),
    Index("ix_jobs_parent_status", "parent_id", "status"),
)

job_dependencies = Table(
    "job_dependencies",
    metadata,
    Column("job_id", UUID(as_uuid=False), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
    Column("depends_on_id", UUID(as_uuid=False), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
    PrimaryKeyConstraint("job_id", "depends_on_id"),
    Index("ix_job_dependencies_depends_on", "depends_on_id"),
)

step_runs = Table(
    "step_runs",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False),
    Column("snapshot_sha", String(40)),
    Column("step_id", Text, nullable=False),
    Column("stage", Integer, nullable=False),
    Column("module_id", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("cache_key", String(64)),
    Column("input_hash", String(64)),
    Column("output_hash", String(64)),
    Column("duration_ms", Integer, nullable=False),
    Column("tool_versions", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("message", Text, nullable=False, server_default=text("''")),
    Column("started_at", ts, nullable=False),
    Column("finished_at", ts, nullable=False),
    CheckConstraint(
        "status IN ('succeeded','failed','skipped','cached','not_applicable','stubbed')",
        name="ck_step_runs_status",
    ),
    Index("ix_step_runs_analysis", "analysis_id", "id"),
)

step_cache = Table(
    "step_cache",
    metadata,
    Column("cache_key", String(64), primary_key=True),
    Column("step_id", Text, nullable=False),
    Column("step_version", Text, nullable=False),
    Column("output_refs", JSONB, nullable=False),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    Column("last_used_at", ts, nullable=False, server_default=text("now()")),
)

blob_cache = Table(
    "blob_cache",
    metadata,
    Column("key", String(64), primary_key=True),
    Column("plugin_id", Text, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    Column("last_used_at", ts, nullable=False, server_default=text("now()")),
)

artifacts = Table(
    "artifacts",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False),
    Column("snapshot_sha", String(40)),
    Column("key", Text, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("path", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("media_type", Text, nullable=False),
    UniqueConstraint(
        "analysis_id",
        "snapshot_sha",
        "key",
        name="uq_artifacts_analysis_snapshot_key",
        postgresql_nulls_not_distinct=True,
    ),
)

findings = Table(
    "findings",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False),
    Column("fingerprint", String(16), nullable=False),
    Column("rank", Integer, nullable=False),
    Column("rule_id", Text, nullable=False),
    Column("module_id", Text, nullable=False),
    Column("dimension", Text, nullable=False),
    Column("category", Text, nullable=False),
    Column("severity", Text, nullable=False),
    Column("confidence", Float, nullable=False),
    Column("is_candidate", Boolean, nullable=False),
    Column("title", Text, nullable=False),
    Column("summary", Text, nullable=False),
    Column("entity_id", Text),
    Column("entity_ids", ARRAY(Text), nullable=False),
    Column("repos", ARRAY(Text), nullable=False),
    Column("verdict", Text),
    Column("primary_span", JSONB),
    Column("priority", Float, nullable=False),
    Column("impact", JSONB),
    Column("effort", Text),
    Column("data", JSONB, nullable=False),
    UniqueConstraint("analysis_id", "fingerprint", name="uq_findings_analysis_fingerprint"),
    Index("ix_findings_analysis_rank", "analysis_id", "rank"),
    Index("ix_findings_analysis_priority", "analysis_id", text("priority DESC")),
    Index("ix_findings_fingerprint", "fingerprint"),
    Index("ix_findings_analysis_rule", "analysis_id", "rule_id"),
)

measures = Table(
    "measures",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False),
    Column("measure_id", Text, nullable=False),
    Column("type", Text, nullable=False),
    Column("rank", Integer, nullable=False),
    Column("finding_fingerprints", ARRAY(Text), nullable=False),
    Column("expected_impact", JSONB, nullable=False),
    Column("effort", Text, nullable=False),
    Column("data", JSONB, nullable=False),
    Index("ix_measures_analysis_rank", "analysis_id", "rank"),
)

comparisons = Table(
    "comparisons",
    metadata,
    _uuid_pk(),
    Column("project_id", UUID(as_uuid=False), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
    Column(
        "base_analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    ),
    Column(
        "head_analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    ),
    Column("config_hash", String(64), nullable=False),
    Column("preset", Text),
    Column("status", Text, nullable=False, server_default=text("'queued'")),
    Column("verdict", Text),
    Column("data", JSONB),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    Column("finished_at", ts),
    UniqueConstraint(
        "base_analysis_id", "head_analysis_id", "config_hash", name="uq_comparisons_pair_config"
    ),
)

llm_calls = Table(
    "llm_calls",
    metadata,
    _uuid_pk(),
    Column("analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="SET NULL")),
    Column("comparison_id", UUID(as_uuid=False), ForeignKey("comparisons.id", ondelete="SET NULL")),
    Column("purpose", Text, nullable=False),
    Column("prompt_hash", String(64), nullable=False),
    Column("provider", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost_eur", Numeric(10, 4), nullable=False),
    Column("cached", Boolean, nullable=False),
    Column("valid", Boolean, nullable=False),
    Column("retried", Boolean, nullable=False),
    Column("rejection_reason", Text),
    Column("response", JSONB),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    Index("ix_llm_calls_prompt_hash", "prompt_hash"),
    Index("ix_llm_calls_created_at", "created_at"),
)

exports = Table(
    "exports",
    metadata,
    _uuid_pk(),
    Column("analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE")),
    Column("comparison_id", UUID(as_uuid=False), ForeignKey("comparisons.id", ondelete="CASCADE")),
    Column("type", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'queued'")),
    Column("path", Text),
    Column("job_id", UUID(as_uuid=False)),
    Column("created_at", ts, nullable=False, server_default=text("now()")),
    CheckConstraint(
        "type IN ('pptx','sarif','report_html','report_pdf','report_md')", name="ck_exports_type"
    ),
)

data_snapshots = Table(
    "data_snapshots",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("source", Text, nullable=False),
    Column("fetched_at", ts, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("path", Text, nullable=False),
    Column("meta", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
)

snippets = Table(
    "snippets",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("analysis_id", UUID(as_uuid=False), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False),
    Column("repo_key", Text, nullable=False, server_default=text("''")),
    Column("path", Text, nullable=False),
    Column("start_line", Integer, nullable=False),
    Column("end_line", Integer, nullable=False),
    Column("commit_sha", String(40), nullable=False),
    Column("language", Text),
    Column("content", Text, nullable=False),
    UniqueConstraint(
        "analysis_id", "repo_key", "path", "start_line", "end_line", name="uq_snippets_location"
    ),
)
