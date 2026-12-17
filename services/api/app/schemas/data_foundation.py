"""Pydantic schemas for the Phase 2 Agricultural Data Foundation API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class DataSourceCreateRequest(BaseModel):
    source_key: str = Field(..., min_length=2, max_length=120)
    source_name: str = Field(..., min_length=2, max_length=200)
    publisher: str = Field(..., min_length=2, max_length=200)
    source_category: str = Field(..., description="apy_statistics, university_advisory, icar_publication, soil_layer, climate_history, spatial_boundary, agro_climatic_zone")
    institution_type: str = "government"
    source_url: Optional[str] = None
    geographic_coverage: str = Field(..., min_length=2, max_length=200)
    temporal_resolution: Optional[str] = None
    spatial_resolution: Optional[str] = None
    units_metadata: Optional[Dict[str, str]] = None
    licence_name: str = Field(..., min_length=2, max_length=200)
    licence_url: Optional[str] = None
    attribution_requirement: Optional[str] = None
    redistribution_allowed: bool = False
    licence_status: str = Field("access_pending", description="verified_reusable, restricted, access_pending, rejected")
    access_status: str = Field("access_pending", description="available, access_pending, unavailable, restricted")
    notes: Optional[str] = None


class DataSourceResponse(BaseModel):
    id: str
    source_key: str
    source_name: str
    publisher: str
    source_category: str
    institution_type: str
    source_url: Optional[str] = None
    geographic_coverage: str
    temporal_resolution: Optional[str] = None
    spatial_resolution: Optional[str] = None
    licence_name: str
    licence_status: str
    access_status: str
    redistribution_allowed: bool
    created_at: datetime


class DatasetVersionResponse(BaseModel):
    id: str
    source_id: str
    version_label: str
    dataset_title: str
    reference_period_start: Optional[str] = None
    reference_period_end: Optional[str] = None
    geographic_coverage: str
    licence_name: str
    redistribution_allowed: bool
    content_sha256: str
    parser_version: str
    file_format: str
    status: str
    is_stale: bool
    freshness_note: Optional[str] = None
    created_at: datetime
    published_at: Optional[datetime] = None


class ValidationIssueResponse(BaseModel):
    id: str
    ingestion_run_id: str
    severity: str
    issue_code: str
    row_number: Optional[int] = None
    field_name: Optional[str] = None
    raw_value: Optional[str] = None
    message: str
    created_at: datetime


class EvidenceCandidateResponse(BaseModel):
    id: str
    document_id: str
    dataset_version_id: str
    review_status: str
    crop_name_raw: Optional[str] = None
    canonical_crop_code: Optional[str] = None
    variety: Optional[str] = None
    agro_climatic_zone_raw: Optional[str] = None
    agro_climatic_zone_code: Optional[str] = None
    zone_mapping_status: str
    district_applicability: Optional[str] = None
    soil_conditions: Optional[str] = None
    season: Optional[str] = None
    sowing_window: Optional[str] = None
    duration_days: Optional[str] = None
    seed_rate: Optional[str] = None
    spacing: Optional[str] = None
    nutrient_guidance: Optional[str] = None
    irrigation_guidance: Optional[str] = None
    crop_protection: Optional[str] = None
    source_applicability: Optional[str] = None
    publication_date: Optional[date] = None
    edition: Optional[str] = None
    page_or_table_ref: str
    supporting_passage: str
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_notes: Optional[str] = None


class EvidenceReviewActionRequest(BaseModel):
    target_status: str = Field(..., description="approved, rejected, pending_review, superseded")
    comment: Optional[str] = None
    superseded_by_id: Optional[str] = None
    reviewed_zone_code: Optional[str] = None
    reviewed_canonical_crop_code: Optional[str] = None


class CropAliasResolveRequest(BaseModel):
    canonical_crop_code: str
    notes: Optional[str] = None


class ProviderCaptureRequest(BaseModel):
    latitude: float = Field(18.52, ge=-90, le=90)
    longitude: float = Field(73.85, ge=-180, le=180)
    district_name: Optional[str] = None
    query_live: bool = False


class DataReadinessResponse(BaseModel):
    generated_at: str
    subjects: List[Dict[str, Any]]
    sources: List[Dict[str, Any]]
    validation_summary: Dict[str, int]
