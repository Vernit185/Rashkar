"""Phase 3 Unified Agronomic Crop Knowledge Base tables

Revision ID: 014_phase3_unified_crop_knowledge_base
Revises: 013_phase2_agricultural_data_foundation
Create Date: 2026-12-17 19:05:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "014_phase3_unified_crop_knowledge_base"
down_revision: Union[str, None] = "013_phase2_agricultural_data_foundation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _existing_cols(inspector: sa.Inspector, table_name: str) -> set[str]:
    if not _has_table(inspector, table_name):
        return set()
    return {c["name"] for c in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # Add cycle_type column to agri_canonical_crops additively
    if _has_table(inspector, "agri_canonical_crops"):
        cols = _existing_cols(inspector, "agri_canonical_crops")
        if "cycle_type" not in cols:
            with op.batch_alter_table("agri_canonical_crops") as batch_op:
                batch_op.add_column(
                    sa.Column("cycle_type", sa.String(length=32), nullable=True, server_default="annual_seasonal")
                )

    if not _has_table(inspector, "crop_knowledge_facts"):
        op.create_table(
            "crop_knowledge_facts",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("canonical_crop_code", sa.String(length=64), nullable=False),
            sa.Column("dimension", sa.String(length=48), nullable=False),
            sa.Column("parameter_key", sa.String(length=80), nullable=False),
            sa.Column("value_raw", sa.Text(), nullable=False),
            sa.Column("unit_raw", sa.String(length=64), nullable=True),
            sa.Column("value_normalized", sa.Text(), nullable=True),
            sa.Column("unit_normalized", sa.String(length=64), nullable=True),
            sa.Column("structured_value_json", sa.JSON(), nullable=True),
            sa.Column("source_id", sa.String(length=120), nullable=True),
            sa.Column("dataset_version_id", sa.String(length=36), nullable=True),
            sa.Column("evidence_candidate_id", sa.String(length=36), nullable=True),
            sa.Column("page_or_table_ref", sa.String(length=150), nullable=True),
            sa.Column("supporting_passage", sa.Text(), nullable=True),
            sa.Column("geographic_scope", sa.String(length=32), nullable=False, server_default="agro_climatic_zone"),
            sa.Column("agro_climatic_zone_code", sa.String(length=16), nullable=True),
            sa.Column("district_name", sa.String(length=120), nullable=True),
            sa.Column("taluka_name", sa.String(length=120), nullable=True),
            sa.Column("soil_mapping_unit_code", sa.String(length=64), nullable=True),
            sa.Column("season_code", sa.String(length=48), nullable=True),
            sa.Column("soil_conditions_note", sa.Text(), nullable=True),
            sa.Column("valid_from", sa.Date(), nullable=True),
            sa.Column("valid_to", sa.Date(), nullable=True),
            sa.Column("evidence_tier", sa.String(length=32), nullable=False, server_default="tier_2"),
            sa.Column("is_hard_constraint", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_legacy_migrated", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("review_status", sa.String(length=32), nullable=False, server_default="pending_review"),
            sa.Column("reviewed_by", sa.String(length=120), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("review_notes", sa.Text(), nullable=True),
            sa.Column("superseded_by_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_ckf_crop", "crop_knowledge_facts", ["canonical_crop_code"])
        op.create_index("ix_ckf_dimension", "crop_knowledge_facts", ["dimension"])
        op.create_index("ix_ckf_param", "crop_knowledge_facts", ["parameter_key"])
        op.create_index("ix_ckf_status", "crop_knowledge_facts", ["review_status"])
        op.create_index("ix_ckf_acz", "crop_knowledge_facts", ["agro_climatic_zone_code"])

    if not _has_table(inspector, "crop_knowledge_audit"):
        op.create_table(
            "crop_knowledge_audit",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("entity_type", sa.String(length=48), nullable=False),
            sa.Column("entity_id", sa.String(length=36), nullable=False),
            sa.Column("previous_status", sa.String(length=32), nullable=True),
            sa.Column("new_status", sa.String(length=32), nullable=False),
            sa.Column("actor_id", sa.String(length=120), nullable=False),
            sa.Column("actor_email", sa.String(length=200), nullable=True),
            sa.Column("comment", sa.Text(), nullable=True),
            sa.Column("snapshot_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_cka_entity", "crop_knowledge_audit", ["entity_type", "entity_id"])

    if not _has_table(inspector, "crop_knowledge_conflicts"):
        op.create_table(
            "crop_knowledge_conflicts",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("canonical_crop_code", sa.String(length=64), nullable=False),
            sa.Column("dimension", sa.String(length=48), nullable=False),
            sa.Column("parameter_key", sa.String(length=80), nullable=False),
            sa.Column("applicability_key", sa.String(length=255), nullable=False),
            sa.Column("fact_a_id", sa.String(length=36), nullable=False),
            sa.Column("fact_b_id", sa.String(length=36), nullable=False),
            sa.Column("value_a", sa.Text(), nullable=False),
            sa.Column("value_b", sa.Text(), nullable=False),
            sa.Column("source_a_id", sa.String(length=120), nullable=True),
            sa.Column("source_b_id", sa.String(length=120), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="unresolved"),
            sa.Column("selected_fact_id", sa.String(length=36), nullable=True),
            sa.Column("resolved_by", sa.String(length=120), nullable=True),
            sa.Column("resolved_at", sa.DateTime(), nullable=True),
            sa.Column("resolution_notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_ckc_crop", "crop_knowledge_conflicts", ["canonical_crop_code"])
        op.create_index("ix_ckc_status", "crop_knowledge_conflicts", ["status"])

    if not _has_table(inspector, "crop_knowledge_cycles"):
        op.create_table(
            "crop_knowledge_cycles",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("canonical_crop_code", sa.String(length=64), nullable=False),
            sa.Column("cycle_type", sa.String(length=32), nullable=False),
            sa.Column("cycle_code", sa.String(length=48), nullable=False),
            sa.Column("cycle_label", sa.String(length=120), nullable=False),
            sa.Column("agro_climatic_zone_code", sa.String(length=16), nullable=True),
            sa.Column("district_name", sa.String(length=120), nullable=True),
            sa.Column("sowing_or_pruning_window", sa.String(length=150), nullable=True),
            sa.Column("harvest_window", sa.String(length=150), nullable=True),
            sa.Column("duration_days_min", sa.Integer(), nullable=True),
            sa.Column("duration_days_max", sa.Integer(), nullable=True),
            sa.Column("source_id", sa.String(length=120), nullable=True),
            sa.Column("page_or_table_ref", sa.String(length=150), nullable=True),
            sa.Column("evidence_tier", sa.String(length=32), nullable=False, server_default="tier_2"),
            sa.Column("review_status", sa.String(length=32), nullable=False, server_default="pending_review"),
            sa.Column("reviewed_by", sa.String(length=120), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_cc_crop", "crop_knowledge_cycles", ["canonical_crop_code"])

    if not _has_table(inspector, "crop_varieties"):
        op.create_table(
            "crop_varieties",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("canonical_crop_code", sa.String(length=64), nullable=False),
            sa.Column("variety_code", sa.String(length=80), nullable=False),
            sa.Column("variety_name", sa.String(length=150), nullable=False),
            sa.Column("releasing_institution", sa.String(length=200), nullable=False),
            sa.Column("agro_climatic_zone_code", sa.String(length=16), nullable=True),
            sa.Column("district_applicability", sa.String(length=200), nullable=True),
            sa.Column("season_code", sa.String(length=48), nullable=True),
            sa.Column("duration_days_min", sa.Integer(), nullable=True),
            sa.Column("duration_days_max", sa.Integer(), nullable=True),
            sa.Column("traits_json", sa.JSON(), nullable=True),
            sa.Column("source_id", sa.String(length=120), nullable=False),
            sa.Column("dataset_version_id", sa.String(length=36), nullable=True),
            sa.Column("evidence_candidate_id", sa.String(length=36), nullable=True),
            sa.Column("page_or_table_ref", sa.String(length=150), nullable=True),
            sa.Column("valid_from", sa.Date(), nullable=True),
            sa.Column("valid_to", sa.Date(), nullable=True),
            sa.Column("evidence_tier", sa.String(length=32), nullable=False, server_default="tier_2"),
            sa.Column("review_status", sa.String(length=32), nullable=False, server_default="pending_review"),
            sa.Column("reviewed_by", sa.String(length=120), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("supplier_availability_claimed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("canonical_crop_code", "variety_code", name="uq_crop_variety_code"),
        )
        op.create_index("ix_cv_crop", "crop_varieties", ["canonical_crop_code"])

    if not _has_table(inspector, "crop_rotation_intercropping"):
        op.create_table(
            "crop_rotation_intercropping",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("relationship_type", sa.String(length=32), nullable=False),
            sa.Column("primary_crop_code", sa.String(length=64), nullable=False),
            sa.Column("companion_or_previous_crop_code", sa.String(length=64), nullable=False),
            sa.Column("compatibility_status", sa.String(length=40), nullable=False, server_default="exploratory_unverified"),
            sa.Column("nutrient_interaction", sa.Text(), nullable=True),
            sa.Column("pest_disease_carryover", sa.Text(), nullable=True),
            sa.Column("agro_climatic_zone_code", sa.String(length=16), nullable=True),
            sa.Column("season_code", sa.String(length=48), nullable=True),
            sa.Column("source_id", sa.String(length=120), nullable=True),
            sa.Column("page_or_table_ref", sa.String(length=150), nullable=True),
            sa.Column("evidence_tier", sa.String(length=32), nullable=False, server_default="tier_2"),
            sa.Column("review_status", sa.String(length=32), nullable=False, server_default="pending_review"),
            sa.Column("reviewed_by", sa.String(length=120), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_cri_primary", "crop_rotation_intercropping", ["primary_crop_code"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for tbl in (
        "crop_rotation_intercropping",
        "crop_varieties",
        "crop_knowledge_cycles",
        "crop_knowledge_conflicts",
        "crop_knowledge_audit",
        "crop_knowledge_facts",
    ):
        if _has_table(inspector, tbl):
            op.drop_table(tbl)
