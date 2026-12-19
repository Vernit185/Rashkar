"""Phase 5C Evidence Rights Verification Lifecycle & Source Metadata

Revision ID: 018_phase5c_evidence_rights_and_sources
Revises: 017_phase5b_vidarbha_evidence_batch1
Create Date: 2026-12-19 22:35:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "018_phase5c_evidence_rights_and_sources"
down_revision: Union[str, None] = "017_phase5b_vidarbha_evidence_batch1"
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


def _rights_columns(include_licence_url: bool) -> list[sa.Column]:
    cols = [
        sa.Column("rights_status", sa.String(length=32), nullable=False, server_default="unverified"),
        sa.Column("rights_holder", sa.String(length=255), nullable=True),
        sa.Column("licence_identifier", sa.String(length=120), nullable=True),
        sa.Column("permission_evidence", sa.Text(), nullable=True),
        sa.Column("permission_evidence_uri", sa.String(length=500), nullable=True),
        sa.Column("permitted_use", sa.Text(), nullable=True),
        sa.Column("commercial_use_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("derivative_works_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("excerpt_allowed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("attribution_requirements", sa.Text(), nullable=True),
        sa.Column("territorial_restrictions", sa.String(length=255), nullable=True),
        sa.Column("rights_expiry_date", sa.Date(), nullable=True),
        sa.Column("rights_verified_by", sa.String(length=120), nullable=True),
        sa.Column("rights_verified_at", sa.DateTime(), nullable=True),
        sa.Column("rights_conflict_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("rights_conflict_notes", sa.Text(), nullable=True),
        sa.Column("third_party_materials_restricted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("third_party_materials_notes", sa.Text(), nullable=True),
    ]
    if include_licence_url:
        cols.append(sa.Column("licence_url", sa.String(length=500), nullable=True))
    return cols


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    _add_missing_columns(inspector, "agri_data_sources", _rights_columns(include_licence_url=False))
    if _has_table(inspector, "agri_data_sources"):
        existing_idx = {idx["name"] for idx in inspector.get_indexes("agri_data_sources")}
        if "ix_agri_data_sources_rights_status" not in existing_idx:
            op.create_index("ix_agri_data_sources_rights_status", "agri_data_sources", ["rights_status"])
        # Preserve existing licence metadata while mapping initial rights_status deterministically
        op.execute(
            sa.text(
                """
                UPDATE agri_data_sources
                SET rights_status = CASE licence_status
                    WHEN 'verified_reusable' THEN 'permission_granted'
                    WHEN 'non_commercial_restricted' THEN 'restricted_noncommercial'
                    WHEN 'permission_pending' THEN 'permission_pending'
                    WHEN 'restricted' THEN 'permission_denied'
                    WHEN 'rejected' THEN 'permission_denied'
                    ELSE 'unverified'
                END
                WHERE rights_status = 'unverified'
                """
            )
        )

    _add_missing_columns(inspector, "agri_dataset_versions", _rights_columns(include_licence_url=True))
    if _has_table(inspector, "agri_dataset_versions"):
        existing_idx = {idx["name"] for idx in inspector.get_indexes("agri_dataset_versions")}
        if "ix_agri_dataset_versions_rights_status" not in existing_idx:
            op.create_index("ix_agri_dataset_versions_rights_status", "agri_dataset_versions", ["rights_status"])

    _add_missing_columns(
        inspector,
        "agri_evidence_candidates",
        [
            sa.Column("contains_third_party_material", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("third_party_rights_note", sa.Text(), nullable=True),
            sa.Column("ai_generated_fraction_note", sa.String(length=200), nullable=True),
        ],
    )

    if not _has_table(inspector, "agri_source_rights_audit"):
        op.create_table(
            "agri_source_rights_audit",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("source_id", sa.String(length=36), sa.ForeignKey("agri_data_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("previous_rights_status", sa.String(length=32), nullable=True),
            sa.Column("new_rights_status", sa.String(length=32), nullable=False),
            sa.Column("actor_id", sa.String(length=120), nullable=False),
            sa.Column("actor_email", sa.String(length=200), nullable=True),
            sa.Column("action", sa.String(length=32), nullable=False, server_default="update"),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("licence_url", sa.String(length=500), nullable=True),
            sa.Column("permission_evidence", sa.Text(), nullable=True),
            sa.Column("permission_evidence_uri", sa.String(length=500), nullable=True),
            sa.Column("commercial_use_allowed", sa.Boolean(), nullable=True),
            sa.Column("rights_expiry_date", sa.Date(), nullable=True),
            sa.Column("snapshot_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_agri_source_rights_audit_source_id", "agri_source_rights_audit", ["source_id"])
        op.create_index("ix_agri_source_rights_audit_dataset_version_id", "agri_source_rights_audit", ["dataset_version_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_table(inspector, "agri_source_rights_audit"):
        for idx_name in ("ix_agri_source_rights_audit_dataset_version_id", "ix_agri_source_rights_audit_source_id"):
            if idx_name in {idx["name"] for idx in inspector.get_indexes("agri_source_rights_audit")}:
                op.drop_index(idx_name, table_name="agri_source_rights_audit")
        op.drop_table("agri_source_rights_audit")

    for tbl, idx_name in (
        ("agri_dataset_versions", "ix_agri_dataset_versions_rights_status"),
        ("agri_data_sources", "ix_agri_data_sources_rights_status"),
    ):
        if _has_table(inspector, tbl):
            existing_idx = {idx["name"] for idx in inspector.get_indexes(tbl)}
            if idx_name in existing_idx:
                op.drop_index(idx_name, table_name=tbl)

    drop_rights_cols = tuple(c.name for c in _rights_columns(include_licence_url=False))
    for tbl, cols in (
        ("agri_evidence_candidates", ("contains_third_party_material", "third_party_rights_note", "ai_generated_fraction_note")),
        ("agri_dataset_versions", drop_rights_cols + ("licence_url",)),
        ("agri_data_sources", drop_rights_cols),
    ):
        existing = _existing_cols(inspector, tbl)
        drop_list = [c for c in cols if c in existing]
        if drop_list:
            with op.batch_alter_table(tbl) as batch_op:
                for c in drop_list:
                    batch_op.drop_column(c)
