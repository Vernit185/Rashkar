"""Phase 2 Agricultural Data Foundation tables (registry, APY, aliases, evidence review, climate/soil snapshots)

Revision ID: 013_phase2_agricultural_data_foundation
Revises: 012_phase1_geospatial_foundation
Create Date: 2026-12-17 18:45:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "013_phase2_agricultural_data_foundation"
down_revision: Union[str, None] = "012_phase1_geospatial_foundation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_table(inspector, "agri_data_sources"):
        op.create_table(
            "agri_data_sources",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("source_key", sa.String(length=120), nullable=False, unique=True),
            sa.Column("source_name", sa.String(length=200), nullable=False),
            sa.Column("publisher", sa.String(length=200), nullable=False),
            sa.Column("source_category", sa.String(length=64), nullable=False),
            sa.Column("institution_type", sa.String(length=64), nullable=False, server_default="government"),
            sa.Column("source_url", sa.String(length=500), nullable=True),
            sa.Column("geographic_coverage", sa.String(length=200), nullable=False),
            sa.Column("temporal_resolution", sa.String(length=100), nullable=True),
            sa.Column("spatial_resolution", sa.String(length=100), nullable=True),
            sa.Column("units_metadata", sa.JSON(), nullable=True),
            sa.Column("licence_name", sa.String(length=200), nullable=False),
            sa.Column("licence_url", sa.String(length=500), nullable=True),
            sa.Column("attribution_requirement", sa.Text(), nullable=True),
            sa.Column("redistribution_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("licence_status", sa.String(length=32), nullable=False, server_default="access_pending"),
            sa.Column("access_status", sa.String(length=32), nullable=False, server_default="access_pending"),
            sa.Column("ownership_user_id", sa.String(length=36), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_agri_data_sources_source_key", "agri_data_sources", ["source_key"])
        op.create_index("ix_agri_data_sources_source_category", "agri_data_sources", ["source_category"])
        op.create_index("ix_agri_data_sources_ownership_user_id", "agri_data_sources", ["ownership_user_id"])

    if not _has_table(inspector, "agri_dataset_versions"):
        op.create_table(
            "agri_dataset_versions",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("source_id", sa.String(length=36), sa.ForeignKey("agri_data_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version_label", sa.String(length=80), nullable=False),
            sa.Column("dataset_title", sa.String(length=255), nullable=False),
            sa.Column("source_url", sa.String(length=500), nullable=True),
            sa.Column("access_date", sa.Date(), nullable=True),
            sa.Column("publication_date", sa.Date(), nullable=True),
            sa.Column("reference_period_start", sa.String(length=32), nullable=True),
            sa.Column("reference_period_end", sa.String(length=32), nullable=True),
            sa.Column("geographic_coverage", sa.String(length=200), nullable=False),
            sa.Column("temporal_resolution", sa.String(length=100), nullable=True),
            sa.Column("spatial_resolution", sa.String(length=100), nullable=True),
            sa.Column("units_json", sa.JSON(), nullable=True),
            sa.Column("licence_name", sa.String(length=200), nullable=False),
            sa.Column("attribution_requirement", sa.Text(), nullable=True),
            sa.Column("redistribution_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("parser_version", sa.String(length=64), nullable=False),
            sa.Column("file_format", sa.String(length=32), nullable=False),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("storage_uri", sa.String(length=500), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="registered"),
            sa.Column("is_stale", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("freshness_note", sa.Text(), nullable=True),
            sa.Column("created_by", sa.String(length=120), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("published_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("source_id", "version_label", name="uq_agri_dataset_source_version"),
            sa.UniqueConstraint("source_id", "content_sha256", name="uq_agri_dataset_source_sha256"),
        )
        op.create_index("ix_agri_dataset_versions_source_id", "agri_dataset_versions", ["source_id"])
        op.create_index("ix_agri_dataset_versions_content_sha256", "agri_dataset_versions", ["content_sha256"])
        op.create_index("ix_agri_dataset_versions_status", "agri_dataset_versions", ["status"])

    if not _has_table(inspector, "agri_ingestion_runs"):
        op.create_table(
            "agri_ingestion_runs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("triggered_by", sa.String(length=120), nullable=True),
            sa.Column("adapter_name", sa.String(length=100), nullable=False),
            sa.Column("parser_version", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="started"),
            sa.Column("records_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("records_ingested", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("records_skipped", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("anomaly_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("metrics_json", sa.JSON(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=False),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_agri_ingestion_runs_dataset_version_id", "agri_ingestion_runs", ["dataset_version_id"])
        op.create_index("ix_agri_ingestion_runs_status", "agri_ingestion_runs", ["status"])

    if not _has_table(inspector, "agri_validation_issues"):
        op.create_table(
            "agri_validation_issues",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("ingestion_run_id", sa.String(length=36), sa.ForeignKey("agri_ingestion_runs.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("severity", sa.String(length=16), nullable=False),
            sa.Column("issue_code", sa.String(length=64), nullable=False),
            sa.Column("row_number", sa.Integer(), nullable=True),
            sa.Column("field_name", sa.String(length=100), nullable=True),
            sa.Column("raw_value", sa.Text(), nullable=True),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("context_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_agri_validation_issues_run_id", "agri_validation_issues", ["ingestion_run_id"])
        op.create_index("ix_agri_validation_issues_version_id", "agri_validation_issues", ["dataset_version_id"])

    if not _has_table(inspector, "agri_canonical_crops"):
        op.create_table(
            "agri_canonical_crops",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("canonical_code", sa.String(length=64), nullable=False, unique=True),
            sa.Column("english_name", sa.String(length=150), nullable=False),
            sa.Column("scientific_name", sa.String(length=150), nullable=True),
            sa.Column("crop_catalog_id", sa.String(length=50), nullable=True),
            sa.Column("category", sa.String(length=64), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_agri_canonical_crops_code", "agri_canonical_crops", ["canonical_code"])

    if not _has_table(inspector, "agri_crop_aliases"):
        op.create_table(
            "agri_crop_aliases",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("canonical_crop_id", sa.String(length=36), sa.ForeignKey("agri_canonical_crops.id", ondelete="SET NULL"), nullable=True),
            sa.Column("raw_name", sa.String(length=150), nullable=False),
            sa.Column("normalized_name", sa.String(length=150), nullable=False),
            sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
            sa.Column("script", sa.String(length=32), nullable=False, server_default="latin"),
            sa.Column("mapping_status", sa.String(length=32), nullable=False, server_default="approved"),
            sa.Column("candidate_crop_codes_json", sa.JSON(), nullable=True),
            sa.Column("reviewed_by", sa.String(length=120), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("normalized_name", "language", name="uq_agri_crop_alias_norm_lang"),
        )
        op.create_index("ix_agri_crop_aliases_normalized_name", "agri_crop_aliases", ["normalized_name"])
        op.create_index("ix_agri_crop_aliases_mapping_status", "agri_crop_aliases", ["mapping_status"])

    if not _has_table(inspector, "agri_apy_statistics"):
        op.create_table(
            "agri_apy_statistics",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("ingestion_run_id", sa.String(length=36), sa.ForeignKey("agri_ingestion_runs.id", ondelete="CASCADE"), nullable=False),
            sa.Column("state_name", sa.String(length=100), nullable=False, server_default="Maharashtra"),
            sa.Column("district_name", sa.String(length=120), nullable=False),
            sa.Column("crop_name_raw", sa.String(length=150), nullable=False),
            sa.Column("canonical_crop_code", sa.String(length=64), nullable=True),
            sa.Column("alias_resolution_status", sa.String(length=32), nullable=False, server_default="unmapped"),
            sa.Column("crop_year", sa.Integer(), nullable=False),
            sa.Column("season_raw", sa.String(length=64), nullable=False),
            sa.Column("season_normalized", sa.String(length=32), nullable=False),
            sa.Column("raw_area", sa.Float(), nullable=True),
            sa.Column("raw_area_unit", sa.String(length=32), nullable=False, server_default="hectare"),
            sa.Column("raw_production", sa.Float(), nullable=True),
            sa.Column("raw_production_unit", sa.String(length=32), nullable=False, server_default="tonne"),
            sa.Column("raw_yield", sa.Float(), nullable=True),
            sa.Column("raw_yield_unit", sa.String(length=32), nullable=False, server_default="tonne/hectare"),
            sa.Column("raw_record_json", sa.JSON(), nullable=True),
            sa.Column("area_hectares", sa.Float(), nullable=True),
            sa.Column("production_tonnes", sa.Float(), nullable=True),
            sa.Column("yield_tonnes_per_hectare", sa.Float(), nullable=True),
            sa.Column("calculated_yield_tonnes_per_hectare", sa.Float(), nullable=True),
            sa.Column("is_duplicate", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("has_anomaly", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("anomaly_flags_json", sa.JSON(), nullable=True),
            sa.Column("source_period", sa.String(length=64), nullable=True),
            sa.Column("source_last_updated", sa.Date(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index(
            "ix_apy_district_season_crop_year",
            "agri_apy_statistics",
            ["district_name", "season_normalized", "crop_name_raw", "crop_year"],
        )
        op.create_index("ix_agri_apy_statistics_version_id", "agri_apy_statistics", ["dataset_version_id"])

    if not _has_table(inspector, "agri_source_documents"):
        op.create_table(
            "agri_source_documents",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_id", sa.String(length=36), sa.ForeignKey("agri_data_sources.id", ondelete="CASCADE"), nullable=False),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("mime_type", sa.String(length=120), nullable=False),
            sa.Column("storage_uri", sa.String(length=500), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("publisher_institution", sa.String(length=150), nullable=False),
            sa.Column("document_title", sa.String(length=255), nullable=False),
            sa.Column("publication_date", sa.Date(), nullable=True),
            sa.Column("edition", sa.String(length=80), nullable=True),
            sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("extracted_pages_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not _has_table(inspector, "agri_evidence_candidates"):
        op.create_table(
            "agri_evidence_candidates",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("document_id", sa.String(length=36), sa.ForeignKey("agri_source_documents.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("review_status", sa.String(length=32), nullable=False, server_default="imported"),
            sa.Column("crop_name_raw", sa.String(length=150), nullable=True),
            sa.Column("canonical_crop_code", sa.String(length=64), nullable=True),
            sa.Column("variety", sa.String(length=200), nullable=True),
            sa.Column("agro_climatic_zone_raw", sa.String(length=200), nullable=True),
            sa.Column("agro_climatic_zone_code", sa.String(length=16), nullable=True),
            sa.Column("zone_mapping_status", sa.String(length=32), nullable=False, server_default="unmapped"),
            sa.Column("district_applicability", sa.String(length=255), nullable=True),
            sa.Column("soil_conditions", sa.Text(), nullable=True),
            sa.Column("season", sa.String(length=64), nullable=True),
            sa.Column("sowing_window", sa.String(length=150), nullable=True),
            sa.Column("duration_days", sa.String(length=80), nullable=True),
            sa.Column("seed_rate", sa.String(length=150), nullable=True),
            sa.Column("spacing", sa.String(length=150), nullable=True),
            sa.Column("nutrient_guidance", sa.Text(), nullable=True),
            sa.Column("irrigation_guidance", sa.Text(), nullable=True),
            sa.Column("crop_protection", sa.Text(), nullable=True),
            sa.Column("source_applicability", sa.Text(), nullable=True),
            sa.Column("publication_date", sa.Date(), nullable=True),
            sa.Column("edition", sa.String(length=80), nullable=True),
            sa.Column("page_or_table_ref", sa.String(length=120), nullable=False),
            sa.Column("supporting_passage", sa.Text(), nullable=False),
            sa.Column("extraction_method", sa.String(length=64), nullable=False, server_default="deterministic_pdf_parser"),
            sa.Column("extraction_notes", sa.Text(), nullable=True),
            sa.Column("reviewed_by", sa.String(length=120), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("review_notes", sa.Text(), nullable=True),
            sa.Column("superseded_by_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_agri_evidence_review_status", "agri_evidence_candidates", ["review_status"])

    if not _has_table(inspector, "agri_evidence_review_audit"):
        op.create_table(
            "agri_evidence_review_audit",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("candidate_id", sa.String(length=36), sa.ForeignKey("agri_evidence_candidates.id", ondelete="CASCADE"), nullable=False),
            sa.Column("previous_status", sa.String(length=32), nullable=True),
            sa.Column("new_status", sa.String(length=32), nullable=False),
            sa.Column("actor_id", sa.String(length=120), nullable=False),
            sa.Column("actor_email", sa.String(length=200), nullable=True),
            sa.Column("comment", sa.Text(), nullable=True),
            sa.Column("snapshot_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not _has_table(inspector, "agri_soil_layer_records"):
        op.create_table(
            "agri_soil_layer_records",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider_name", sa.String(length=150), nullable=False),
            sa.Column("geographic_key", sa.String(length=150), nullable=False),
            sa.Column("spatial_resolution_or_scale", sa.String(length=100), nullable=False),
            sa.Column("methodology", sa.String(length=200), nullable=False),
            sa.Column("source_date", sa.String(length=64), nullable=True),
            sa.Column("licence_name", sa.String(length=200), nullable=False),
            sa.Column("is_laboratory_measurement", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("availability_status", sa.String(length=32), nullable=False, server_default="available"),
            sa.Column("parameters_json", sa.JSON(), nullable=True),
            sa.Column("uncertainty_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if not _has_table(inspector, "agri_climate_observations"):
        op.create_table(
            "agri_climate_observations",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("dataset_version_id", sa.String(length=36), sa.ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider_name", sa.String(length=150), nullable=False),
            sa.Column("district_name", sa.String(length=120), nullable=True),
            sa.Column("latitude", sa.Float(), nullable=True),
            sa.Column("longitude", sa.Float(), nullable=True),
            sa.Column("period_start", sa.String(length=32), nullable=False),
            sa.Column("period_end", sa.String(length=32), nullable=False),
            sa.Column("temporal_resolution", sa.String(length=64), nullable=False),
            sa.Column("is_historical_reference", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("provider_status", sa.String(length=32), nullable=False, server_default="available"),
            sa.Column("rainfall_mm", sa.Float(), nullable=True),
            sa.Column("temp_mean_c", sa.Float(), nullable=True),
            sa.Column("temp_min_c", sa.Float(), nullable=True),
            sa.Column("temp_max_c", sa.Float(), nullable=True),
            sa.Column("indicators_json", sa.JSON(), nullable=True),
            sa.Column("units_json", sa.JSON(), nullable=False),
            sa.Column("error_detail", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for tbl in (
        "agri_climate_observations",
        "agri_soil_layer_records",
        "agri_evidence_review_audit",
        "agri_evidence_candidates",
        "agri_source_documents",
        "agri_apy_statistics",
        "agri_crop_aliases",
        "agri_canonical_crops",
        "agri_validation_issues",
        "agri_ingestion_runs",
        "agri_dataset_versions",
        "agri_data_sources",
    ):
        if _has_table(inspector, tbl):
            op.drop_table(tbl)
