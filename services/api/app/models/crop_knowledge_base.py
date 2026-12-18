"""SQLAlchemy ORM models for the Phase 3 Unified Agronomic Crop Knowledge Base."""

from __future__ import annotations

import uuid
from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)

from cropnet.services.api.app.models.soil_and_farm import Base


class CropKnowledgeFactModel(Base):
    __tablename__ = "crop_knowledge_facts"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    canonical_crop_code = Column(String(64), nullable=False, index=True)
    dimension = Column(String(48), nullable=False, index=True)
    parameter_key = Column(String(80), nullable=False, index=True)
    value_raw = Column(Text, nullable=False)
    unit_raw = Column(String(64), nullable=True)
    value_normalized = Column(Text, nullable=True)
    unit_normalized = Column(String(64), nullable=True)
    structured_value_json = Column(JSON, nullable=True)

    # Full evidence & source provenance
    source_id = Column(String(120), nullable=True, index=True)
    dataset_version_id = Column(String(36), nullable=True, index=True)
    evidence_candidate_id = Column(String(36), nullable=True, index=True)
    page_or_table_ref = Column(String(150), nullable=True)
    supporting_passage = Column(Text, nullable=True)

    # Geographic, seasonal & soil applicability (never extrapolated silently)
    geographic_scope = Column(String(32), nullable=False, default="agro_climatic_zone", index=True)
    agro_climatic_zone_code = Column(String(16), nullable=True, index=True)
    district_name = Column(String(120), nullable=True, index=True)
    taluka_name = Column(String(120), nullable=True)
    soil_mapping_unit_code = Column(String(64), nullable=True)
    season_code = Column(String(48), nullable=True, index=True)
    soil_conditions_note = Column(Text, nullable=True)
    valid_from = Column(Date, nullable=True)
    valid_to = Column(Date, nullable=True)
    applicable_year = Column(Integer, nullable=True)
    temporal_status = Column(String(48), nullable=False, default="current")  # current | archived_2025 | historical_unconfirmed

    # Evidence tier & field-level review lifecycle
    evidence_tier = Column(String(32), nullable=False, default="tier_2", index=True)
    is_hard_constraint = Column(Boolean, nullable=False, default=False)
    is_legacy_migrated = Column(Boolean, nullable=False, default=False)
    review_status = Column(String(32), nullable=False, default="pending_review", index=True)
    reviewed_by = Column(String(120), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_notes = Column(Text, nullable=True)
    superseded_by_id = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class CropKnowledgeAuditModel(Base):
    __tablename__ = "crop_knowledge_audit"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    entity_type = Column(String(48), nullable=False, index=True)
    entity_id = Column(String(36), nullable=False, index=True)
    previous_status = Column(String(32), nullable=True)
    new_status = Column(String(32), nullable=False)
    actor_id = Column(String(120), nullable=False)
    actor_email = Column(String(200), nullable=True)
    comment = Column(Text, nullable=True)
    snapshot_json = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class CropKnowledgeConflictModel(Base):
    __tablename__ = "crop_knowledge_conflicts"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    canonical_crop_code = Column(String(64), nullable=False, index=True)
    dimension = Column(String(48), nullable=False)
    parameter_key = Column(String(80), nullable=False)
    applicability_key = Column(String(255), nullable=False, index=True)
    fact_a_id = Column(String(36), nullable=False, index=True)
    fact_b_id = Column(String(36), nullable=False, index=True)
    value_a = Column(Text, nullable=False)
    value_b = Column(Text, nullable=False)
    source_a_id = Column(String(120), nullable=True)
    source_b_id = Column(String(120), nullable=True)
    status = Column(String(32), nullable=False, default="unresolved", index=True)
    selected_fact_id = Column(String(36), nullable=True)
    resolved_by = Column(String(120), nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    resolution_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class CropKnowledgeCycleModel(Base):
    __tablename__ = "crop_knowledge_cycles"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    canonical_crop_code = Column(String(64), nullable=False, index=True)
    cycle_type = Column(String(32), nullable=False)  # annual_seasonal, perennial_horticultural
    cycle_code = Column(String(48), nullable=False, index=True)
    cycle_label = Column(String(120), nullable=False)
    agro_climatic_zone_code = Column(String(16), nullable=True, index=True)
    district_name = Column(String(120), nullable=True)
    sowing_or_pruning_window = Column(String(150), nullable=True)
    harvest_window = Column(String(150), nullable=True)
    duration_days_min = Column(Integer, nullable=True)
    duration_days_max = Column(Integer, nullable=True)
    source_id = Column(String(120), nullable=True)
    page_or_table_ref = Column(String(150), nullable=True)
    evidence_tier = Column(String(32), nullable=False, default="tier_2")
    review_status = Column(String(32), nullable=False, default="pending_review", index=True)
    reviewed_by = Column(String(120), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class CropVarietyModel(Base):
    __tablename__ = "crop_varieties"
    __table_args__ = (
        UniqueConstraint("canonical_crop_code", "variety_code", name="uq_crop_variety_code"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    canonical_crop_code = Column(String(64), nullable=False, index=True)
    variety_code = Column(String(80), nullable=False, index=True)
    variety_name = Column(String(150), nullable=False)
    releasing_institution = Column(String(200), nullable=False)
    agro_climatic_zone_code = Column(String(16), nullable=True, index=True)
    district_applicability = Column(String(200), nullable=True)
    season_code = Column(String(48), nullable=True)
    duration_days_min = Column(Integer, nullable=True)
    duration_days_max = Column(Integer, nullable=True)
    traits_json = Column(JSON, nullable=True)
    source_id = Column(String(120), nullable=False)
    dataset_version_id = Column(String(36), nullable=True)
    evidence_candidate_id = Column(String(36), nullable=True)
    page_or_table_ref = Column(String(150), nullable=True)
    valid_from = Column(Date, nullable=True)
    valid_to = Column(Date, nullable=True)
    applicable_year = Column(Integer, nullable=True)
    temporal_status = Column(String(48), nullable=False, default="current")  # current | archived_2025 | historical_unconfirmed
    evidence_tier = Column(String(32), nullable=False, default="tier_2")
    review_status = Column(String(32), nullable=False, default="pending_review", index=True)
    reviewed_by = Column(String(120), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    supplier_availability_claimed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class CropRotationIntercroppingModel(Base):
    __tablename__ = "crop_rotation_intercropping"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    relationship_type = Column(String(32), nullable=False, index=True)
    primary_crop_code = Column(String(64), nullable=False, index=True)
    companion_or_previous_crop_code = Column(String(64), nullable=False, index=True)
    compatibility_status = Column(String(40), nullable=False, default="exploratory_unverified")
    nutrient_interaction = Column(Text, nullable=True)
    pest_disease_carryover = Column(Text, nullable=True)
    agro_climatic_zone_code = Column(String(16), nullable=True, index=True)
    season_code = Column(String(48), nullable=True)
    source_id = Column(String(120), nullable=True)
    page_or_table_ref = Column(String(150), nullable=True)
    evidence_tier = Column(String(32), nullable=False, default="tier_2")
    review_status = Column(String(32), nullable=False, default="pending_review", index=True)
    reviewed_by = Column(String(120), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
