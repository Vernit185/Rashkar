"""Phase 5B Vidarbha Evidence Batch 1 metadata columns

Revision ID: 017_phase5b_vidarbha_evidence_batch1
Revises: 016_phase5a_evidence_activation
Create Date: 2026-12-19 14:55:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "017_phase5b_vidarbha_evidence_batch1"
down_revision: Union[str, None] = "016_phase5a_evidence_activation"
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
            sa.Column("language_code", sa.String(length=16), nullable=True),
            sa.Column("last_ingestion_error", sa.Text(), nullable=True),
            sa.Column("last_attempted_at", sa.DateTime(), nullable=True),
            sa.Column("last_succeeded_at", sa.DateTime(), nullable=True),
        ],
    )

    _add_missing_columns(
        inspector,
        "agri_source_documents",
        [
            sa.Column("language_code", sa.String(length=16), nullable=True),
            sa.Column("publication_year", sa.Integer(), nullable=True),
            sa.Column("is_scanned", sa.Boolean(), nullable=False, server_default=sa.false()),
        ],
    )

    _add_missing_columns(
        inspector,
        "agri_evidence_candidates",
        [
            sa.Column("evidence_category", sa.String(length=48), nullable=False, server_default="baseline_recommendation"),
            sa.Column("source_region_zone", sa.String(length=120), nullable=True),
            sa.Column("taluka_exceptions", sa.Text(), nullable=True),
            sa.Column("language_code", sa.String(length=16), nullable=True),
        ],
    )
    if _has_table(inspector, "agri_evidence_candidates"):
        existing_idx = {idx["name"] for idx in inspector.get_indexes("agri_evidence_candidates")}
        if "ix_agri_evidence_candidates_evidence_category" not in existing_idx:
            op.create_index(
                "ix_agri_evidence_candidates_evidence_category",
                "agri_evidence_candidates",
                ["evidence_category"],
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _has_table(inspector, "agri_evidence_candidates"):
        existing_idx = {idx["name"] for idx in inspector.get_indexes("agri_evidence_candidates")}
        if "ix_agri_evidence_candidates_evidence_category" in existing_idx:
            op.drop_index("ix_agri_evidence_candidates_evidence_category", table_name="agri_evidence_candidates")
    for tbl, cols in (
        ("agri_evidence_candidates", ("evidence_category", "source_region_zone", "taluka_exceptions", "language_code")),
        ("agri_source_documents", ("language_code", "publication_year", "is_scanned")),
        ("agri_data_sources", ("language_code", "last_ingestion_error", "last_attempted_at", "last_succeeded_at")),
    ):
        existing = _existing_cols(inspector, tbl)
        drop_list = [c for c in cols if c in existing]
        if drop_list:
            with op.batch_alter_table(tbl) as batch_op:
                for c in drop_list:
                    batch_op.drop_column(c)
