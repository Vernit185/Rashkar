"""SQLAlchemy models for the centralized Phase 2 Agricultural Data Foundation."""

from __future__ import annotations

import uuid
from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from cropnet.services.api.app.models.soil_and_farm import Base


EVIDENCE_LIFECYCLE_STATUSES = (
    "imported",
    "extracted",
    "pending_review",
    "approved",
    "rejected",
    "superseded",
)

RIGHTS_STATUS_VALUES = (
    "unverified",
    "permission_pending",
    "permission_granted",
    "restricted_noncommercial",
    "permission_denied",
    "expired",
    "superseded",
)


class DataSourceRegistryModel(Base):
    __tablename__ = "agri_data_sources"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_key = Column(String(120), nullable=False, unique=True, index=True)
    source_name = Column(String(200), nullable=False)
    publisher = Column(String(200), nullable=False)
    source_category = Column(String(64), nullable=False, index=True)
    institution_type = Column(String(64), nullable=False, default="government")
    source_url = Column(String(500), nullable=True)
    geographic_coverage = Column(String(200), nullable=False)
    temporal_resolution = Column(String(100), nullable=True)
    spatial_resolution = Column(String(100), nullable=True)
    units_metadata = Column(JSON, nullable=True)
    licence_name = Column(String(200), nullable=False)
    licence_url = Column(String(500), nullable=True)
    attribution_requirement = Column(Text, nullable=True)
    redistribution_allowed = Column(Boolean, nullable=False, default=False)
    licence_status = Column(String(32), nullable=False, default="access_pending")  # verified_reusable, non_commercial_restricted, permission_pending, restricted, access_pending, rejected
    access_status = Column(String(32), nullable=False, default="access_pending")   # available, access_pending, unavailable, restricted
    publication_year = Column(Integer, nullable=True)
    source_type = Column(String(48), nullable=True)  # pdf_publication, webpage, dataset, api
    permitted_usage = Column(String(120), nullable=True)
    # Phase 5C granular rights verification fields
    rights_status = Column(String(32), nullable=False, default="unverified", index=True)
    rights_holder = Column(String(255), nullable=True)
    licence_identifier = Column(String(120), nullable=True)
    permission_evidence = Column(Text, nullable=True)
    permission_evidence_uri = Column(String(500), nullable=True)
    permitted_use = Column(Text, nullable=True)
    commercial_use_allowed = Column(Boolean, nullable=False, default=False)
    derivative_works_allowed = Column(Boolean, nullable=False, default=False)
    excerpt_allowed = Column(Boolean, nullable=False, default=True)
    attribution_requirements = Column(Text, nullable=True)
    territorial_restrictions = Column(String(255), nullable=True)
    rights_expiry_date = Column(Date, nullable=True)
    rights_verified_by = Column(String(120), nullable=True)
    rights_verified_at = Column(DateTime, nullable=True)
    rights_conflict_flag = Column(Boolean, nullable=False, default=False)
    rights_conflict_notes = Column(Text, nullable=True)
    third_party_materials_restricted = Column(Boolean, nullable=False, default=False)
    third_party_materials_notes = Column(Text, nullable=True)

    ingestion_status = Column(String(48), nullable=False, default="registered")
    language_code = Column(String(16), nullable=True)
    last_ingestion_error = Column(Text, nullable=True)
    last_attempted_at = Column(DateTime, nullable=True)
    last_succeeded_at = Column(DateTime, nullable=True)
    ownership_user_id = Column(String(36), nullable=True, index=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    versions = relationship("DatasetVersionModel", back_populates="source", cascade="all, delete-orphan")


class DatasetVersionModel(Base):
    __tablename__ = "agri_dataset_versions"
    __table_args__ = (
        UniqueConstraint("source_id", "version_label", name="uq_agri_dataset_source_version"),
        UniqueConstraint("source_id", "content_sha256", name="uq_agri_dataset_source_sha256"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_id = Column(String(36), ForeignKey("agri_data_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    version_label = Column(String(80), nullable=False)
    dataset_title = Column(String(255), nullable=False)
    source_url = Column(String(500), nullable=True)
    access_date = Column(Date, nullable=True)
    publication_date = Column(Date, nullable=True)
    reference_period_start = Column(String(32), nullable=True)
    reference_period_end = Column(String(32), nullable=True)
    geographic_coverage = Column(String(200), nullable=False)
    temporal_resolution = Column(String(100), nullable=True)
    spatial_resolution = Column(String(100), nullable=True)
    units_json = Column(JSON, nullable=True)
    licence_name = Column(String(200), nullable=False)
    licence_url = Column(String(500), nullable=True)
    attribution_requirement = Column(Text, nullable=True)
    redistribution_allowed = Column(Boolean, nullable=False, default=False)
    # Phase 5C document-version level rights metadata
    rights_status = Column(String(32), nullable=False, default="unverified", index=True)
    rights_holder = Column(String(255), nullable=True)
    licence_identifier = Column(String(120), nullable=True)
    permission_evidence = Column(Text, nullable=True)
    permission_evidence_uri = Column(String(500), nullable=True)
    permitted_use = Column(Text, nullable=True)
    commercial_use_allowed = Column(Boolean, nullable=False, default=False)
    derivative_works_allowed = Column(Boolean, nullable=False, default=False)
    excerpt_allowed = Column(Boolean, nullable=False, default=True)
    attribution_requirements = Column(Text, nullable=True)
    territorial_restrictions = Column(String(255), nullable=True)
    rights_expiry_date = Column(Date, nullable=True)
    rights_verified_by = Column(String(120), nullable=True)
    rights_verified_at = Column(DateTime, nullable=True)
    rights_conflict_flag = Column(Boolean, nullable=False, default=False)
    rights_conflict_notes = Column(Text, nullable=True)
    third_party_materials_restricted = Column(Boolean, nullable=False, default=False)
    third_party_materials_notes = Column(Text, nullable=True)
    content_sha256 = Column(String(64), nullable=False, index=True)
    parser_version = Column(String(64), nullable=False)
    file_format = Column(String(32), nullable=False)
    file_size_bytes = Column(Integer, nullable=False, default=0)
    storage_uri = Column(String(500), nullable=True)
    status = Column(String(32), nullable=False, default="registered", index=True)  # registered, ingesting, ingested, failed, published, superseded, access_pending
    is_stale = Column(Boolean, nullable=False, default=False)
    freshness_note = Column(Text, nullable=True)
    created_by = Column(String(120), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    published_at = Column(DateTime, nullable=True)

    source = relationship("DataSourceRegistryModel", back_populates="versions")
    ingestion_runs = relationship("DataIngestionRunModel", back_populates="dataset_version", cascade="all, delete-orphan")
    validation_issues = relationship("DataValidationIssueModel", back_populates="dataset_version", cascade="all, delete-orphan")


class DataIngestionRunModel(Base):
    __tablename__ = "agri_ingestion_runs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    triggered_by = Column(String(120), nullable=True)
    adapter_name = Column(String(100), nullable=False)
    parser_version = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="started", index=True)
    records_total = Column(Integer, nullable=False, default=0)
    records_ingested = Column(Integer, nullable=False, default=0)
    records_skipped = Column(Integer, nullable=False, default=0)
    duplicate_count = Column(Integer, nullable=False, default=0)
    anomaly_count = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    metrics_json = Column(JSON, nullable=True)
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    dataset_version = relationship("DatasetVersionModel", back_populates="ingestion_runs")
    issues = relationship("DataValidationIssueModel", back_populates="ingestion_run", cascade="all, delete-orphan")


class DataValidationIssueModel(Base):
    __tablename__ = "agri_validation_issues"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    ingestion_run_id = Column(String(36), ForeignKey("agri_ingestion_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    severity = Column(String(16), nullable=False, index=True)  # error, warning, info
    issue_code = Column(String(64), nullable=False, index=True)
    row_number = Column(Integer, nullable=True)
    field_name = Column(String(100), nullable=True)
    raw_value = Column(Text, nullable=True)
    message = Column(Text, nullable=False)
    context_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    ingestion_run = relationship("DataIngestionRunModel", back_populates="issues")
    dataset_version = relationship("DatasetVersionModel", back_populates="validation_issues")


class CanonicalCropIdentityModel(Base):
    __tablename__ = "agri_canonical_crops"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    canonical_code = Column(String(64), nullable=False, unique=True, index=True)
    english_name = Column(String(150), nullable=False)
    scientific_name = Column(String(150), nullable=True)
    crop_catalog_id = Column(String(50), nullable=True, index=True)
    category = Column(String(64), nullable=True)
    cycle_type = Column(String(32), nullable=True, default="annual_seasonal")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    aliases = relationship("CropAliasMappingModel", back_populates="canonical_crop", cascade="all, delete-orphan")


class CropAliasMappingModel(Base):
    __tablename__ = "agri_crop_aliases"
    __table_args__ = (
        UniqueConstraint("normalized_name", "language", name="uq_agri_crop_alias_norm_lang"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    canonical_crop_id = Column(String(36), ForeignKey("agri_canonical_crops.id", ondelete="SET NULL"), nullable=True, index=True)
    raw_name = Column(String(150), nullable=False)
    normalized_name = Column(String(150), nullable=False, index=True)
    language = Column(String(16), nullable=False, default="en")  # en, mr, hi
    script = Column(String(32), nullable=False, default="latin")  # latin, devanagari
    mapping_status = Column(String(32), nullable=False, default="approved", index=True)  # approved, ambiguous_review_required, rejected
    candidate_crop_codes_json = Column(JSON, nullable=True)
    reviewed_by = Column(String(120), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    canonical_crop = relationship("CanonicalCropIdentityModel", back_populates="aliases")


class ApyObservationModel(Base):
    __tablename__ = "agri_apy_statistics"
    __table_args__ = (
        Index("ix_apy_district_season_crop_year", "district_name", "season_normalized", "crop_name_raw", "crop_year"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    ingestion_run_id = Column(String(36), ForeignKey("agri_ingestion_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    state_name = Column(String(100), nullable=False, default="Maharashtra")
    district_name = Column(String(120), nullable=False, index=True)
    crop_name_raw = Column(String(150), nullable=False, index=True)
    canonical_crop_code = Column(String(64), nullable=True, index=True)
    alias_resolution_status = Column(String(32), nullable=False, default="unmapped")
    crop_year = Column(Integer, nullable=False, index=True)
    season_raw = Column(String(64), nullable=False)
    season_normalized = Column(String(32), nullable=False, index=True)

    raw_area = Column(Float, nullable=True)
    raw_area_unit = Column(String(32), nullable=False, default="hectare")
    raw_production = Column(Float, nullable=True)
    raw_production_unit = Column(String(32), nullable=False, default="tonne")
    raw_yield = Column(Float, nullable=True)
    raw_yield_unit = Column(String(32), nullable=False, default="tonne/hectare")
    raw_record_json = Column(JSON, nullable=True)

    area_hectares = Column(Float, nullable=True)
    production_tonnes = Column(Float, nullable=True)
    yield_tonnes_per_hectare = Column(Float, nullable=True)
    calculated_yield_tonnes_per_hectare = Column(Float, nullable=True)

    is_duplicate = Column(Boolean, nullable=False, default=False)
    has_anomaly = Column(Boolean, nullable=False, default=False)
    anomaly_flags_json = Column(JSON, nullable=True)
    source_period = Column(String(64), nullable=True)
    source_last_updated = Column(Date, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class SourceDocumentModel(Base):
    __tablename__ = "agri_source_documents"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id = Column(String(36), ForeignKey("agri_data_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    mime_type = Column(String(120), nullable=False)
    storage_uri = Column(String(500), nullable=False)
    content_sha256 = Column(String(64), nullable=False, index=True)
    publisher_institution = Column(String(150), nullable=False)
    document_title = Column(String(255), nullable=False)
    publication_date = Column(Date, nullable=True)
    edition = Column(String(80), nullable=True)
    page_count = Column(Integer, nullable=False, default=0)
    extracted_pages_json = Column(JSON, nullable=True)
    source_url = Column(String(500), nullable=True)
    fetch_status = Column(String(48), nullable=True)
    http_status_code = Column(Integer, nullable=True)
    final_url = Column(String(500), nullable=True)
    ocr_pages_count = Column(Integer, nullable=False, default=0)
    extraction_summary_json = Column(JSON, nullable=True)
    language_code = Column(String(16), nullable=True)
    publication_year = Column(Integer, nullable=True)
    is_scanned = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    candidates = relationship("AgriculturalEvidenceCandidateModel", back_populates="document", cascade="all, delete-orphan")


class AgriculturalEvidenceCandidateModel(Base):
    __tablename__ = "agri_evidence_candidates"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = Column(String(36), ForeignKey("agri_source_documents.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    review_status = Column(String(32), nullable=False, default="imported", index=True)

    crop_name_raw = Column(String(150), nullable=True, index=True)
    canonical_crop_code = Column(String(64), nullable=True, index=True)
    variety = Column(String(200), nullable=True)
    agro_climatic_zone_raw = Column(String(200), nullable=True)
    agro_climatic_zone_code = Column(String(16), nullable=True, index=True)
    zone_mapping_status = Column(String(32), nullable=False, default="unmapped")
    district_applicability = Column(String(255), nullable=True)
    soil_conditions = Column(Text, nullable=True)
    season = Column(String(64), nullable=True)
    sowing_window = Column(String(150), nullable=True)
    duration_days = Column(String(80), nullable=True)
    seed_rate = Column(String(150), nullable=True)
    spacing = Column(String(150), nullable=True)
    nutrient_guidance = Column(Text, nullable=True)
    irrigation_guidance = Column(Text, nullable=True)
    crop_protection = Column(Text, nullable=True)
    source_applicability = Column(Text, nullable=True)

    publication_date = Column(Date, nullable=True)
    edition = Column(String(80), nullable=True)
    page_or_table_ref = Column(String(120), nullable=False)
    supporting_passage = Column(Text, nullable=False)
    extraction_method = Column(String(64), nullable=False, default="deterministic_pdf_parser")
    extraction_notes = Column(Text, nullable=True)

    # Phase 5A structured normalization & verification metadata
    candidate_fact_type = Column(String(48), nullable=True, index=True)
    extracted_value_raw = Column(Text, nullable=True)
    extracted_value_normalized = Column(Text, nullable=True)
    extracted_unit = Column(String(64), nullable=True)
    evidence_tier = Column(String(32), nullable=False, default="tier_2")
    temporal_status = Column(String(48), nullable=False, default="historical_unconfirmed")  # current_confirmed, archived_2025, historical_unconfirmed
    applicable_year = Column(Integer, nullable=True)
    geography_original = Column(String(255), nullable=True)
    vidarbha_districts_json = Column(JSON, nullable=True)
    conflict_flags_json = Column(JSON, nullable=True)
    missing_unit_flag = Column(Boolean, nullable=False, default=False)
    ambiguous_crop_flag = Column(Boolean, nullable=False, default=False)
    uncertain_geography_flag = Column(Boolean, nullable=False, default=False)
    promoted_fact_id = Column(String(36), nullable=True, index=True)
    promoted_variety_id = Column(String(36), nullable=True, index=True)
    promoted_rotation_id = Column(String(36), nullable=True, index=True)
    evidence_category = Column(String(48), nullable=False, default="baseline_recommendation", index=True)
    source_region_zone = Column(String(120), nullable=True)
    taluka_exceptions = Column(Text, nullable=True)
    language_code = Column(String(16), nullable=True)
    contains_third_party_material = Column(Boolean, nullable=False, default=False)
    third_party_rights_note = Column(Text, nullable=True)
    ai_generated_fraction_note = Column(String(200), nullable=True)

    reviewed_by = Column(String(120), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_notes = Column(Text, nullable=True)
    superseded_by_id = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    document = relationship("SourceDocumentModel", back_populates="candidates")
    audit_events = relationship("EvidenceReviewAuditModel", back_populates="candidate", cascade="all, delete-orphan")


class EvidenceReviewAuditModel(Base):
    __tablename__ = "agri_evidence_review_audit"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    candidate_id = Column(String(36), ForeignKey("agri_evidence_candidates.id", ondelete="CASCADE"), nullable=False, index=True)
    previous_status = Column(String(32), nullable=True)
    new_status = Column(String(32), nullable=False)
    actor_id = Column(String(120), nullable=False)
    actor_email = Column(String(200), nullable=True)
    comment = Column(Text, nullable=True)
    snapshot_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    candidate = relationship("AgriculturalEvidenceCandidateModel", back_populates="audit_events")


class SourceRightsAuditModel(Base):
    __tablename__ = "agri_source_rights_audit"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    source_id = Column(String(36), ForeignKey("agri_data_sources.id", ondelete="CASCADE"), nullable=False, index=True)
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="SET NULL"), nullable=True, index=True)
    previous_rights_status = Column(String(32), nullable=True)
    new_rights_status = Column(String(32), nullable=False)
    actor_id = Column(String(120), nullable=False)
    actor_email = Column(String(200), nullable=True)
    action = Column(String(32), nullable=False, default="update")
    reason = Column(Text, nullable=False)
    licence_url = Column(String(500), nullable=True)
    permission_evidence = Column(Text, nullable=True)
    permission_evidence_uri = Column(String(500), nullable=True)
    commercial_use_allowed = Column(Boolean, nullable=True)
    rights_expiry_date = Column(Date, nullable=True)
    snapshot_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class SoilLayerObservationRecordModel(Base):
    __tablename__ = "agri_soil_layer_records"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_name = Column(String(150), nullable=False)
    geographic_key = Column(String(150), nullable=False, index=True)
    spatial_resolution_or_scale = Column(String(100), nullable=False)
    methodology = Column(String(200), nullable=False)
    source_date = Column(String(64), nullable=True)
    licence_name = Column(String(200), nullable=False)
    is_laboratory_measurement = Column(Boolean, nullable=False, default=False)
    availability_status = Column(String(32), nullable=False, default="available")
    parameters_json = Column(JSON, nullable=True)
    uncertainty_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ClimateObservationRecordModel(Base):
    __tablename__ = "agri_climate_observations"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_version_id = Column(String(36), ForeignKey("agri_dataset_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_name = Column(String(150), nullable=False, index=True)
    district_name = Column(String(120), nullable=True, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    period_start = Column(String(32), nullable=False)
    period_end = Column(String(32), nullable=False)
    temporal_resolution = Column(String(64), nullable=False)
    is_historical_reference = Column(Boolean, nullable=False, default=True)
    provider_status = Column(String(32), nullable=False, default="available")  # available, provider_error, missing_observation
    rainfall_mm = Column(Float, nullable=True)
    temp_mean_c = Column(Float, nullable=True)
    temp_min_c = Column(Float, nullable=True)
    temp_max_c = Column(Float, nullable=True)
    indicators_json = Column(JSON, nullable=True)
    units_json = Column(JSON, nullable=False)
    error_detail = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
