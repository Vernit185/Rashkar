"""Authenticated read and admin-authorized governance endpoints for the Unified Crop Knowledge Base."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user, require_admin
from cropnet.services.api.app.models.crop_knowledge_base import (
    CropKnowledgeConflictModel,
    CropKnowledgeFactModel,
    CropRotationIntercroppingModel,
    CropVarietyModel,
)
from cropnet.services.api.app.schemas.crop_knowledge_base import (
    CanonicalCropItemResponse,
    ConflictResolveRequest,
    CropCycleCreateRequest,
    CropVarietyCreateRequest,
    KnowledgeFactCreateRequest,
    KnowledgeFactReviewRequest,
    RotationIntercroppingCreateRequest,
    SimpleReviewRequest,
    UnifiedCropProfileResponse,
)
from cropnet.services.api.app.services.crop_knowledge.canonical_registry import (
    MAHARASHTRA_CANONICAL_CROPS,
    resolve_canonical_crop_id,
)
from cropnet.services.api.app.services.crop_knowledge.unified_service import (
    KnowledgeGovernanceError,
    compute_crop_knowledge_coverage,
    create_crop_cycle,
    create_crop_variety,
    create_knowledge_fact,
    create_rotation_intercropping,
    ensure_unified_catalogue_seeded,
    get_operational_crop_profile,
    migrate_legacy_seed_rules,
    resolve_knowledge_conflict,
    review_knowledge_fact,
    review_rotation_intercropping,
    review_variety,
)

router = APIRouter()


@router.get("/catalogue", response_model=List[CanonicalCropItemResponse])
async def list_canonical_catalogue(
    category: Optional[str] = Query(None),
    cycle_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """List authoritative canonical Maharashtra crops across all categories."""
    ensure_unified_catalogue_seeded(db)
    items = []
    for spec in MAHARASHTRA_CANONICAL_CROPS:
        if category and category.strip().lower() not in spec.category.lower():
            continue
        if cycle_type and cycle_type.strip().lower() != spec.cycle_type.lower():
            continue
        items.append(
            CanonicalCropItemResponse(
                canonical_code=spec.canonical_code,
                english_name=spec.english_name,
                scientific_name=spec.scientific_name,
                marathi_name=spec.marathi_name,
                hindi_name=spec.hindi_name,
                category=spec.category,
                cycle_type=spec.cycle_type,
                crop_catalog_id=spec.crop_catalog_id,
                legacy_ids=list(spec.legacy_ids),
            )
        )
    return items


@router.get("/coverage")
async def get_crop_knowledge_coverage(
    category: Optional[str] = Query(None),
    zone_code: Optional[str] = Query(None),
    season_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Report approved, pending, conflicting, stale, and missing coverage across crops and dimensions."""
    try:
        return compute_crop_knowledge_coverage(
            db, category=category, zone_code=zone_code, season_code=season_code
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/crops/{crop_ref}", response_model=UnifiedCropProfileResponse)
async def get_unified_crop_profile(
    crop_ref: str,
    zone_code: Optional[str] = Query(None),
    district_name: Optional[str] = Query(None),
    season_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Return ONLY approved, current, geographically applicable agronomic knowledge (or insufficient_evidence)."""
    try:
        return UnifiedCropProfileResponse(
            **get_operational_crop_profile(
                db,
                crop_ref,
                zone_code=zone_code,
                district_name=district_name,
                season_code=season_code,
            )
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/crops/{crop_ref}/varieties")
async def list_approved_varieties(
    crop_ref: str,
    zone_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    try:
        prof = get_operational_crop_profile(db, crop_ref, zone_code=zone_code)
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "canonical_crop_code": prof["canonical_crop_code"],
        "varieties": prof["approved_varieties"],
        "status": "available" if prof["approved_varieties"] else "insufficient_evidence",
    }


@router.get("/crops/{crop_ref}/rotations")
async def list_approved_rotations(
    crop_ref: str,
    zone_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    try:
        prof = get_operational_crop_profile(db, crop_ref, zone_code=zone_code)
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "canonical_crop_code": prof["canonical_crop_code"],
        "rotations_and_intercropping": prof["approved_rotations_intercropping"],
        "status": "available" if prof["approved_rotations_intercropping"] else "insufficient_evidence",
    }


# ── Admin Governance & Review Endpoints ──


@router.get("/facts")
async def list_facts_for_review(
    crop_ref: Optional[str] = Query(None),
    review_status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    q = db.query(CropKnowledgeFactModel)
    if crop_ref:
        resolved = resolve_canonical_crop_id(crop_ref, db=db) or crop_ref
        q = q.filter(CropKnowledgeFactModel.canonical_crop_code == resolved)
    if review_status:
        q = q.filter(CropKnowledgeFactModel.review_status == review_status)
    rows = q.order_by(CropKnowledgeFactModel.created_at.desc()).limit(300).all()
    return [
        {
            "id": r.id,
            "canonical_crop_code": r.canonical_crop_code,
            "dimension": r.dimension,
            "parameter_key": r.parameter_key,
            "value_raw": r.value_raw,
            "unit_raw": r.unit_raw,
            "geographic_scope": r.geographic_scope,
            "agro_climatic_zone_code": r.agro_climatic_zone_code,
            "district_name": r.district_name,
            "source_id": r.source_id,
            "evidence_tier": r.evidence_tier,
            "review_status": r.review_status,
            "is_hard_constraint": r.is_hard_constraint,
        }
        for r in rows
    ]


@router.post("/facts", status_code=status.HTTP_201_CREATED)
async def submit_knowledge_fact(
    payload: KnowledgeFactCreateRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        fact, conflicts = create_knowledge_fact(
            db,
            actor_id=str(current_user.user_id),
            **payload.model_dump(),
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "fact_id": fact.id,
        "canonical_crop_code": fact.canonical_crop_code,
        "review_status": fact.review_status,
        "conflicts_detected": [c.id for c in conflicts],
    }


@router.post("/facts/{fact_id}/review")
async def review_fact_endpoint(
    fact_id: str,
    payload: KnowledgeFactReviewRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        fact = review_knowledge_fact(
            db,
            fact_id=fact_id,
            target_status=payload.target_status.strip(),
            reviewer_id=str(current_user.user_id),
            reviewer_email=current_user.email,
            comment=payload.comment,
            superseded_by_id=payload.superseded_by_id,
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "fact_id": fact.id,
        "review_status": fact.review_status,
        "reviewed_by": fact.reviewed_by,
        "reviewed_at": fact.reviewed_at,
    }


@router.get("/conflicts")
async def list_knowledge_conflicts(
    status_filter: str = Query("unresolved"),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    rows = (
        db.query(CropKnowledgeConflictModel)
        .filter(CropKnowledgeConflictModel.status == status_filter)
        .all()
    )
    return [
        {
            "id": c.id,
            "canonical_crop_code": c.canonical_crop_code,
            "dimension": c.dimension,
            "parameter_key": c.parameter_key,
            "fact_a_id": c.fact_a_id,
            "fact_b_id": c.fact_b_id,
            "value_a": c.value_a,
            "value_b": c.value_b,
            "source_a_id": c.source_a_id,
            "source_b_id": c.source_b_id,
            "status": c.status,
        }
        for c in rows
    ]


@router.post("/conflicts/{conflict_id}/resolve")
async def resolve_conflict_endpoint(
    conflict_id: str,
    payload: ConflictResolveRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        resolved = resolve_knowledge_conflict(
            db,
            conflict_id=conflict_id,
            selected_fact_id=payload.selected_fact_id,
            reviewer_id=str(current_user.user_id),
            reviewer_email=current_user.email,
            resolution_notes=payload.resolution_notes,
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "conflict_id": resolved.id,
        "status": resolved.status,
        "selected_fact_id": resolved.selected_fact_id,
        "resolved_by": resolved.resolved_by,
    }


@router.post("/cycles", status_code=status.HTTP_201_CREATED)
async def create_cycle_endpoint(
    payload: CropCycleCreateRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        row = create_crop_cycle(
            db,
            reviewer_id=str(current_user.user_id),
            **payload.model_dump(),
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"id": row.id, "canonical_crop_code": row.canonical_crop_code, "cycle_type": row.cycle_type, "review_status": row.review_status}


@router.post("/varieties", status_code=status.HTTP_201_CREATED)
async def create_variety_endpoint(
    payload: CropVarietyCreateRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        row = create_crop_variety(db, actor_id=str(current_user.user_id), **payload.model_dump())
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"id": row.id, "variety_code": row.variety_code, "review_status": row.review_status}


@router.post("/varieties/{variety_id}/review")
async def review_variety_endpoint(
    variety_id: str,
    payload: SimpleReviewRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        row = review_variety(
            db,
            variety_id=variety_id,
            target_status=payload.target_status.strip(),
            reviewer_id=str(current_user.user_id),
            reviewer_email=current_user.email,
            comment=payload.comment,
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"id": row.id, "review_status": row.review_status}


@router.post("/rotations", status_code=status.HTTP_201_CREATED)
async def create_rotation_endpoint(
    payload: RotationIntercroppingCreateRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        row = create_rotation_intercropping(db, actor_id=str(current_user.user_id), **payload.model_dump())
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"id": row.id, "review_status": row.review_status}


@router.post("/rotations/{rotation_id}/review")
async def review_rotation_endpoint(
    rotation_id: str,
    payload: SimpleReviewRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    try:
        row = review_rotation_intercropping(
            db,
            rotation_id=rotation_id,
            target_status=payload.target_status.strip(),
            reviewer_id=str(current_user.user_id),
            reviewer_email=current_user.email,
            comment=payload.comment,
        )
    except KnowledgeGovernanceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"id": row.id, "review_status": row.review_status}


@router.post("/migrate-legacy")
async def migrate_legacy_endpoint(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Migrate Phase 0 seed rules into structured knowledge facts preserving honest evidence tiers."""
    return migrate_legacy_seed_rules(db, actor_id=str(current_user.user_id))
