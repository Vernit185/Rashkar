"""Pydantic schemas for Phase 5A Agronomic Evidence Activation Admin API."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class OfficialUrlIngestRequest(BaseModel):
    version_label: Optional[str] = None
    publication_date: Optional[date] = None
    edition: Optional[str] = None


class SourceLicenceUpdateRequest(BaseModel):
    licence_status: str = Field(
        ...,
        description="verified_reusable | non_commercial_restricted | permission_pending | access_pending | restricted | rejected",
    )
    permitted_usage: Optional[str] = None
    reason: str = Field(..., min_length=3)


class ActivationCandidateReviewRequest(BaseModel):
    action: str = Field(..., description="approve | reject | request_correction")
    reason: str = Field(..., min_length=3)
    evidence_tier: Optional[str] = Field(None, description="tier_1 | tier_2 | tier_3")
    is_hard_constraint: bool = False
    reviewed_canonical_crop_code: Optional[str] = None
    reviewed_zone_code: Optional[str] = None
    reviewed_district_applicability: Optional[str] = None
    reviewed_value_normalized: Optional[str] = None
    reviewed_unit: Optional[str] = None
    reviewed_temporal_status: Optional[str] = None


class VidarbhaBatchRunRequest(BaseModel):
    source_keys: Optional[List[str]] = None
    resume_failed_only: bool = False


class SourceRightsVerificationRequest(BaseModel):
    rights_status: str = Field(
        ...,
        description="unverified | permission_pending | permission_granted | restricted_noncommercial | permission_denied | expired | superseded",
    )
    action: str = Field(default="update", description="approve_rights | reject_rights | mark_expired | supersede | update")
    reason: str = Field(..., min_length=3)
    dataset_version_id: Optional[str] = None
    rights_holder: Optional[str] = None
    licence_identifier: Optional[str] = None
    licence_url: Optional[str] = None
    permission_evidence: Optional[str] = None
    permission_evidence_uri: Optional[str] = None
    permitted_use: Optional[str] = None
    commercial_use_allowed: Optional[bool] = None
    derivative_works_allowed: Optional[bool] = None
    excerpt_allowed: Optional[bool] = None
    redistribution_allowed: Optional[bool] = None
    attribution_requirements: Optional[str] = None
    territorial_restrictions: Optional[str] = None
    rights_expiry_date: Optional[date] = None
    third_party_materials_restricted: Optional[bool] = None
    third_party_materials_notes: Optional[str] = None
    resolve_conflict: bool = False
