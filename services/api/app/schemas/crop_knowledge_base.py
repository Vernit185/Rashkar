"""Pydantic schemas for the Phase 3 Unified Agronomic Crop Knowledge Base API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CanonicalCropItemResponse(BaseModel):
    canonical_code: str
    english_name: str
    scientific_name: str
    marathi_name: str
    hindi_name: str
    category: str
    cycle_type: str
    crop_catalog_id: Optional[str] = None
    legacy_ids: List[str] = Field(default_factory=list)


class KnowledgeFactCreateRequest(BaseModel):
    crop_ref: str = Field(..., description="Canonical crop_code, legacy ID, or verified crop alias")
    dimension: str
    parameter_key: str
    value_raw: str
    unit_raw: Optional[str] = None
    value_normalized: Optional[str] = None
    unit_normalized: Optional[str] = None
    structured_value_json: Optional[Dict[str, Any]] = None
    source_id: Optional[str] = None
    dataset_version_id: Optional[str] = None
    evidence_candidate_id: Optional[str] = None
    page_or_table_ref: Optional[str] = None
    supporting_passage: Optional[str] = None
    geographic_scope: str = Field("agro_climatic_zone", description="state, agro_climatic_zone, district, taluka, soil_mapping_unit")
    agro_climatic_zone_code: Optional[str] = None
    district_name: Optional[str] = None
    taluka_name: Optional[str] = None
    soil_mapping_unit_code: Optional[str] = None
    season_code: Optional[str] = None
    soil_conditions_note: Optional[str] = None
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    evidence_tier: str = Field("tier_2", description="tier_1, tier_2, tier_3, legacy_unverified")
    is_hard_constraint: bool = False


class KnowledgeFactReviewRequest(BaseModel):
    target_status: str = Field(..., description="pending_review, approved, rejected, superseded")
    comment: Optional[str] = None
    superseded_by_id: Optional[str] = None


class ConflictResolveRequest(BaseModel):
    selected_fact_id: str
    resolution_notes: Optional[str] = None


class CropCycleCreateRequest(BaseModel):
    crop_ref: str
    cycle_type: str = Field(..., description="annual_seasonal or perennial_horticultural")
    cycle_code: str
    cycle_label: str
    agro_climatic_zone_code: Optional[str] = None
    district_name: Optional[str] = None
    sowing_or_pruning_window: Optional[str] = None
    harvest_window: Optional[str] = None
    duration_days_min: Optional[int] = None
    duration_days_max: Optional[int] = None
    source_id: Optional[str] = None
    page_or_table_ref: Optional[str] = None
    evidence_tier: str = "tier_2"
    approve_immediately: bool = False


class CropVarietyCreateRequest(BaseModel):
    crop_ref: str
    variety_code: str
    variety_name: str
    releasing_institution: str
    source_id: str
    agro_climatic_zone_code: Optional[str] = None
    district_applicability: Optional[str] = None
    season_code: Optional[str] = None
    duration_days_min: Optional[int] = None
    duration_days_max: Optional[int] = None
    traits_json: Optional[Dict[str, Any]] = None
    dataset_version_id: Optional[str] = None
    evidence_candidate_id: Optional[str] = None
    page_or_table_ref: Optional[str] = None
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None
    evidence_tier: str = "tier_1"


class SimpleReviewRequest(BaseModel):
    target_status: str = Field(..., description="approved, rejected, pending_review, superseded")
    comment: Optional[str] = None


class RotationIntercroppingCreateRequest(BaseModel):
    relationship_type: str = Field(..., description="rotation_preceding, rotation_succeeding, intercropping")
    primary_crop_ref: str
    companion_or_previous_crop_ref: str
    compatibility_status: str = Field(..., description="scientifically_supported, incompatible_avoid, exploratory_unverified")
    nutrient_interaction: Optional[str] = None
    pest_disease_carryover: Optional[str] = None
    agro_climatic_zone_code: Optional[str] = None
    season_code: Optional[str] = None
    source_id: Optional[str] = None
    page_or_table_ref: Optional[str] = None
    evidence_tier: str = "tier_2"
    notes: Optional[str] = None


class UnifiedCropProfileResponse(BaseModel):
    canonical_crop_code: str
    english_name: str
    scientific_name: str
    marathi_name: str
    hindi_name: str
    category: str
    cycle_type: str
    legacy_ids: List[str]
    knowledge_status: str
    operational_facts: List[Dict[str, Any]]
    regional_specific_facts: List[Dict[str, Any]]
    stale_records: List[Dict[str, Any]]
    approved_varieties: List[Dict[str, Any]]
    approved_cycles: List[Dict[str, Any]]
    approved_rotations_intercropping: List[Dict[str, Any]]
    governance_summary: Dict[str, int]
