"""remove the measure plan, the robustness check and stored comparisons

Comparisons are computed on request from the snapshots of one analysis; comparison exports reference the
analysis and the two snapshot SHAs instead of a comparison row.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28 23:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_measures_analysis_rank", table_name="measures")
    op.drop_table("measures")
    op.drop_column("analyses", "robustness")
    op.execute("DELETE FROM exports WHERE comparison_id IS NOT NULL")
    op.drop_column("exports", "comparison_id")
    op.add_column("exports", sa.Column("base_sha", sa.String(length=40), nullable=True))
    op.add_column("exports", sa.Column("head_sha", sa.String(length=40), nullable=True))
    op.drop_column("llm_calls", "comparison_id")
    op.drop_table("comparisons")
    op.execute("DELETE FROM jobs WHERE type IN ('judge_finding', 'robustness_check', 'compare')")


def downgrade() -> None:
    op.create_table(
        "comparisons",
        sa.Column("id", sa.UUID(as_uuid=False), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("project_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("base_analysis_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("head_analysis_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("preset", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["base_analysis_id"], ["analyses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["head_analysis_id"], ["analyses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "base_analysis_id", "head_analysis_id", "config_hash", name="uq_comparisons_pair_config"
        ),
    )
    op.add_column("llm_calls", sa.Column("comparison_id", sa.UUID(as_uuid=False), nullable=True))
    op.create_foreign_key(None, "llm_calls", "comparisons", ["comparison_id"], ["id"], ondelete="SET NULL")
    op.drop_column("exports", "head_sha")
    op.drop_column("exports", "base_sha")
    op.add_column("exports", sa.Column("comparison_id", sa.UUID(as_uuid=False), nullable=True))
    op.create_foreign_key(None, "exports", "comparisons", ["comparison_id"], ["id"], ondelete="CASCADE")
    op.add_column("analyses", sa.Column("robustness", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.create_table(
        "measures",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("analysis_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("measure_id", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("finding_fingerprints", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("expected_impact", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("effort", sa.Text(), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["analysis_id"], ["analyses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_measures_analysis_rank", "measures", ["analysis_id", "rank"], unique=False)
