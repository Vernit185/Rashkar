"""Stabilization schema fixes for farm_decisions, soil_test_reports, and crop evidence columns

Revision ID: 011_stabilization_schema_fixes
Revises: 010_rashkar_tables
Create Date: 2026-12-17 17:00:00.000000

Safely and additively brings Alembic migrations into full alignment with ORM models:
- Creates `farm_decisions` table if missing
- Adds missing `lab_number`, `date_received`, `date_processed`, `depth_provenance` columns to `soil_test_reports`
- Adds missing evidence/provenance columns on `crop_*_requirements` and `crop_regional_suitability`
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "011_stabilization_schema_fixes"
down_revision: Union[str, None] = "010_rashkar_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _existing_cols(inspector: sa.Inspector, table_name: str) -> set:
    if not _has_table(inspector, table_name):
        return set()
    return {c["name"] for c in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 1. Create farm_decisions table if missing
    if not _has_table(inspector, "farm_decisions"):
        op.create_table(
            "farm_decisions",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("user_id", sa.String(length=64), nullable=True),
            sa.Column("farm_id", sa.String(length=64), nullable=True),
            sa.Column("input_validation_status", sa.String(length=64), nullable=True),
            sa.Column("target_season", sa.String(length=64), nullable=True),
            sa.Column("context_json", sa.JSON(), nullable=False),
            sa.Column("decision_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_farm_decisions_user_id", "farm_decisions", ["user_id"])
        op.create_index("ix_farm_decisions_farm_id", "farm_decisions", ["farm_id"])

    # 2. Add missing metadata columns to soil_test_reports
    if _has_table(inspector, "soil_test_reports"):
        str_cols = _existing_cols(inspector, "soil_test_reports")
        with op.batch_alter_table("soil_test_reports") as batch_op:
            if "lab_number" not in str_cols:
                batch_op.add_column(sa.Column("lab_number", sa.String(length=100), nullable=True))
            if "date_received" not in str_cols:
                batch_op.add_column(sa.Column("date_received", sa.DateTime(), nullable=True))
            if "date_processed" not in str_cols:
                batch_op.add_column(sa.Column("date_processed", sa.DateTime(), nullable=True))
            if "depth_provenance" not in str_cols:
                batch_op.add_column(sa.Column("depth_provenance", sa.String(length=50), nullable=True, server_default="UNKNOWN"))

    # 3. Align crop knowledge provenance columns additively
    if _has_table(inspector, "crop_soil_requirements"):
        cols = _existing_cols(inspector, "crop_soil_requirements")
        with op.batch_alter_table("crop_soil_requirements") as batch_op:
            if "ph_best_suited_min" not in cols:
                batch_op.add_column(sa.Column("ph_best_suited_min", sa.Float(), nullable=True))
            if "ph_best_suited_max" not in cols:
                batch_op.add_column(sa.Column("ph_best_suited_max", sa.Float(), nullable=True))
            if "ph_context_notes" not in cols:
                batch_op.add_column(sa.Column("ph_context_notes", sa.Text(), nullable=True))
            if "best_suited_soil_textures" not in cols:
                batch_op.add_column(sa.Column("best_suited_soil_textures", sa.JSON(), nullable=True))
            if "evidence_status" not in cols:
                batch_op.add_column(sa.Column("evidence_status", sa.String(length=50), nullable=True, server_default="derived"))
            if "unverified_parameters" not in cols:
                batch_op.add_column(sa.Column("unverified_parameters", sa.JSON(), nullable=True))

    if _has_table(inspector, "crop_climate_requirements"):
        cols = _existing_cols(inspector, "crop_climate_requirements")
        with op.batch_alter_table("crop_climate_requirements") as batch_op:
            if "temp_reproductive_max_c" not in cols:
                batch_op.add_column(sa.Column("temp_reproductive_max_c", sa.Float(), nullable=True))
            if "temp_reproductive_min_mean_c" not in cols:
                batch_op.add_column(sa.Column("temp_reproductive_min_mean_c", sa.Float(), nullable=True))
            if "thermal_threshold_context" not in cols:
                batch_op.add_column(sa.Column("thermal_threshold_context", sa.Text(), nullable=True))
            if "evidence_status" not in cols:
                batch_op.add_column(sa.Column("evidence_status", sa.String(length=50), nullable=True, server_default="derived"))

    if _has_table(inspector, "crop_water_requirements"):
        cols = _existing_cols(inspector, "crop_water_requirements")
        with op.batch_alter_table("crop_water_requirements") as batch_op:
            if "daily_water_table" not in cols:
                batch_op.add_column(sa.Column("daily_water_table", sa.JSON(), nullable=True))
            if "irrigation_stages_detail" not in cols:
                batch_op.add_column(sa.Column("irrigation_stages_detail", sa.JSON(), nullable=True))
            if "evidence_status" not in cols:
                batch_op.add_column(sa.Column("evidence_status", sa.String(length=50), nullable=True, server_default="derived"))

    if _has_table(inspector, "crop_regional_suitability"):
        cols = _existing_cols(inspector, "crop_regional_suitability")
        with op.batch_alter_table("crop_regional_suitability") as batch_op:
            if "evidence_status" not in cols:
                batch_op.add_column(sa.Column("evidence_status", sa.String(length=50), nullable=True, server_default="regional_screening"))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _has_table(inspector, "farm_decisions"):
        op.drop_index("ix_farm_decisions_farm_id", table_name="farm_decisions")
        op.drop_index("ix_farm_decisions_user_id", table_name="farm_decisions")
        op.drop_table("farm_decisions")
