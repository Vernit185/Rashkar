"""Phase 4 Deterministic Crop Recommendation Engine persistence table

Revision ID: 015_phase4_deterministic_recommendation_engine
Revises: 014_phase3_unified_crop_knowledge_base
Create Date: 2026-12-18 19:45:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "015_phase4_deterministic_recommendation_engine"
down_revision: Union[str, None] = "014_phase3_unified_crop_knowledge_base"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_table(inspector, "recommendation_runs"):
        op.create_table(
            "recommendation_runs",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("parent_run_id", sa.String(length=64), nullable=True),
            sa.Column("owner_id", sa.String(length=36), nullable=False),
            sa.Column("farm_id", sa.String(length=36), nullable=True),
            sa.Column("engine_version", sa.String(length=64), nullable=False),
            sa.Column("knowledge_snapshot_version", sa.String(length=128), nullable=False),
            sa.Column("analysis_date", sa.Date(), nullable=False),
            sa.Column("season_code", sa.String(length=48), nullable=True),
            sa.Column("season_derivation_mode", sa.String(length=48), nullable=False, server_default="unavailable"),
            sa.Column("input_hash", sa.String(length=64), nullable=False),
            sa.Column("evidence_snapshot_hash", sa.String(length=64), nullable=False),
            sa.Column("farm_input_snapshot_json", sa.JSON(), nullable=False),
            sa.Column("spatial_snapshot_json", sa.JSON(), nullable=False),
            sa.Column("evidence_snapshot_json", sa.JSON(), nullable=False),
            sa.Column("result_payload_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
        op.create_index("ix_recommendation_runs_parent_run_id", "recommendation_runs", ["parent_run_id"])
        op.create_index("ix_recommendation_runs_owner_id", "recommendation_runs", ["owner_id"])
        op.create_index("ix_recommendation_runs_farm_id", "recommendation_runs", ["farm_id"])
        op.create_index("ix_recommendation_runs_input_hash", "recommendation_runs", ["input_hash"])
        op.create_index("ix_recommendation_runs_evidence_snapshot_hash", "recommendation_runs", ["evidence_snapshot_hash"])
        op.create_index("ix_recommendation_runs_created_at", "recommendation_runs", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _has_table(inspector, "recommendation_runs"):
        op.drop_table("recommendation_runs")
