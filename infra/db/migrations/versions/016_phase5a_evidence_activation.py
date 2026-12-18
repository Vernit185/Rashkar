"""Phase 5A Agronomic Evidence Activation additive metadata columns

Revision ID: 016_phase5a_evidence_activation
Revises: 015_phase4_deterministic_recommendation_engine
Create Date: 2026-12-18 20:55:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "016_phase5a_evidence_activation"
down_revision: Union[str, None] = "015_phase4_deterministic_recommendation_engine"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _existing_cols(inspector: sa.Inspector, table_name: str) -> set[str]:
    if not _has_table(inspector, table_name):
        return set()
    return {c["name"] for c in inspector.get_columns(table_name)}


def _add_missing_columns(inspector: sa.Inspector, table_name: str, columns: list[sa.Column]) -> None:
    if not _has_table(inspector, table_name):
        return
    existing = _existing_cols(inspector, table_name)
    to_add = [c for c in columns if c.name not in existing]
    if not to_add:
        return
    with op.batch_alter_table(table_name) as batch_op:
        for col in to_add:
            batch_op.add_column(col)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    _add_missing_columns(
        inspector,
        "agri_data_sources",
        [
            sa.Column("publication_year", sa.Integer(), nullable=True),
            sa.Column("source_type", sa.String(length=48), nullable=True),
            sa.Column("permitted_usage", sa.String(length=120), nullable=True),
            sa.Column("ingestion_status", sa.String(length=48), nullable=False, server_default="registered"),
        ],
    )

    _add_missing_columns(
        inspector,
        "agri_source_documents",
        [
            sa.Column("source_url", sa.String(length=500), nullable=True),
            sa.Column("fetch_status", sa.String(length=48), nullable=True),
            sa.Column("http_status_code", sa.Integer(), nullable=True),
            sa.Column("final_url", sa.String(length=500), nullable=True),
            sa.Column("ocr_pages_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("extraction_summary_json", sa.JSON(), nullable=True),
        ],
    )

    _add_missing_columns(
        inspector,
        "agri_evidence_candidates",
        [
            sa.Column("candidate_fact_type", sa.String(length=48), nullable=True),
            sa.Column("extracted_value_raw", sa.Text(), nullable=True),
            sa.Column("extracted_value_normalized", sa.Text(), nullable=True),
            sa.Column("extracted_unit", sa.String(length=64), nullable=True),
            sa.Column("evidence_tier", sa.String(length=32), nullable=False, server_default="tier_2"),
            sa.Column("temporal_status", sa.String(length=48), nullable=False, server_default="historical_unconfirmed"),
            sa.Column("applicable_year", sa.Integer(), nullable=True),
            sa.Column("geography_original", sa.String(length=255), nullable=True),
            sa.Column("vidarbha_districts_json", sa.JSON(), nullable=True),
            sa.Column("conflict_flags_json", sa.JSON(), nullable=True),
            sa.Column("missing_unit_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("ambiguous_crop_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("uncertain_geography_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("promoted_fact_id", sa.String(length=36), nullable=True),
            sa.Column("promoted_variety_id", sa.String(length=36), nullable=True),
            sa.Column("promoted_rotation_id", sa.String(length=36), nullable=True),
        ],
    )

    _add_missing_columns(
        inspector,
        "crop_knowledge_facts",
        [
            sa.Column("applicable_year", sa.Integer(), nullable=True),
            sa.Column("temporal_status", sa.String(length=48), nullable=False, server_default="current"),
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for tbl, cols in (
        ("crop_knowledge_facts", ("applicable_year", "temporal_status")),
        (
            "agri_evidence_candidates",
            (
                "candidate_fact_type",
                "extracted_value_raw",
                "extracted_value_normalized",
                "extracted_unit",
                "evidence_tier",
                "temporal_status",
                "applicable_year",
                "geography_original",
                "vidarbha_districts_json",
                "conflict_flags_json",
                "missing_unit_flag",
                "ambiguous_crop_flag",
                "uncertain_geography_flag",
                "promoted_fact_id",
                "promoted_variety_id",
                "promoted_rotation_id",
            ),
        ),
        (
            "agri_source_documents",
            ("source_url", "fetch_status", "http_status_code", "final_url", "ocr_pages_count", "extraction_summary_json"),
        ),
        ("agri_data_sources", ("publication_year", "source_type", "permitted_usage", "ingestion_status")),
    ):
        existing = _existing_cols(inspector, tbl)
        drop_list = [c for c in cols if c in existing]
        if drop_list:
            with op.batch_alter_table(tbl) as batch_op:
                for c in drop_list:
                    batch_op.drop_column(c)
