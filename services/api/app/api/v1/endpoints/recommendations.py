"""Authenticated REST endpoints for the Phase 4 Deterministic Crop Recommendation Engine."""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user
from cropnet.services.api.app.models.soil_and_farm import FarmModel
from cropnet.services.api.app.schemas.recommendations import (
    RecommendationEvaluateRequest,
    RecommendationHistoryItem,
    RecommendationRunResponse,
)
from cropnet.services.api.app.services.crop_knowledge.unified_service import (
    compute_crop_knowledge_coverage,
)
from cropnet.services.api.app.services.recommendations.engine import (
    evaluate_crop_recommendations,
    get_recommendation_run,
    list_farm_recommendation_history,
    replay_recommendation_run,
)
from cropnet.services.api.app.services.recommendations.input_builder import (
    build_typed_analysis_input,
)

router = APIRouter()


def _verify_owned_farm(farm_id: str, current_user: CurrentUser, db: Session) -> FarmModel:
    try:
        farm_uuid = uuid.UUID(farm_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid farm UUID format: '{farm_id}'",
        ) from exc

    farm = db.query(FarmModel).filter(FarmModel.id == str(farm_uuid)).first()
    if farm is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Farm '{farm_id}' not found.",
        )
    if str(farm.owner_id) != str(current_user.user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this farm.",
        )
    return farm


@router.post("/evaluate", response_model=RecommendationRunResponse)
def evaluate_recommendations(
    payload: RecommendationEvaluateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Run the deterministic Phase 4 agronomic crop recommendation engine."""
    if payload.farm_id:
        _verify_owned_farm(payload.farm_id, current_user, db)

    if payload.analysis_input_override and payload.analysis_input_override.farm_id:
        _verify_owned_farm(payload.analysis_input_override.farm_id, current_user, db)

    try:
        typed_input = build_typed_analysis_input(
            db,
            farm_id=payload.farm_id,
            owner_id=str(current_user.user_id),
            analysis_date=payload.analysis_date,
            manual_season_code=payload.manual_season_code,
            target_crops=payload.target_crops,
            parent_run_id=payload.parent_run_id,
            farmer_inputs=payload.farmer_inputs,
            override=payload.analysis_input_override,
            include_live_soil_raster=payload.include_live_soil_raster,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return evaluate_crop_recommendations(
        db,
        analysis_input=typed_input,
        owner_id=str(current_user.user_id),
        persist=True,
    )


@router.post("/farms/{farm_id}/evaluate", response_model=RecommendationRunResponse)
def evaluate_farm_recommendations(
    farm_id: str,
    payload: Optional[RecommendationEvaluateRequest] = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Run deterministic recommendations for a specific owned farm parcel."""
    _verify_owned_farm(farm_id, current_user, db)
    req = payload or RecommendationEvaluateRequest(farm_id=farm_id)
    typed_input = build_typed_analysis_input(
        db,
        farm_id=farm_id,
        owner_id=str(current_user.user_id),
        analysis_date=req.analysis_date,
        manual_season_code=req.manual_season_code,
        target_crops=req.target_crops,
        parent_run_id=req.parent_run_id,
        farmer_inputs=req.farmer_inputs,
        override=req.analysis_input_override,
        include_live_soil_raster=req.include_live_soil_raster,
    )
    return evaluate_crop_recommendations(
        db,
        analysis_input=typed_input,
        owner_id=str(current_user.user_id),
        persist=True,
    )


@router.get("/runs/{run_id}", response_model=RecommendationRunResponse)
def get_saved_recommendation_run(
    run_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch an immutable saved recommendation run by run_id (owner-only)."""
    try:
        res = get_recommendation_run(db, run_id=run_id, owner_id=str(current_user.user_id))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if res is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Recommendation run '{run_id}' not found.",
        )
    if res.farm_id:
        _verify_owned_farm(res.farm_id, current_user, db)
    return res


@router.get("/runs/{run_id}/replay")
def replay_saved_recommendation_run(
    run_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Reproduce a saved run deterministically from its stored input and evidence snapshot."""
    try:
        return replay_recommendation_run(db, run_id=run_id, owner_id=str(current_user.user_id))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/farms/{farm_id}/history", response_model=List[RecommendationHistoryItem])
def get_farm_recommendation_history(
    farm_id: str,
    limit: int = Query(20, ge=1, le=100),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List immutable recommendation decision history for an owned farm."""
    _verify_owned_farm(farm_id, current_user, db)
    return list_farm_recommendation_history(
        db,
        farm_id=farm_id,
        owner_id=str(current_user.user_id),
        limit=limit,
    )


@router.get("/farms/{farm_id}/coverage")
def get_farm_recommendation_coverage(
    farm_id: str,
    season_code: Optional[str] = Query(None),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Report which Maharashtra crops currently have approved agronomic knowledge for this farm's verified zones."""
    _verify_owned_farm(farm_id, current_user, db)
    typed_input = build_typed_analysis_input(
        db,
        farm_id=farm_id,
        owner_id=str(current_user.user_id),
        manual_season_code=season_code,
    )
    zone_codes = [z.zone_code for z in typed_input.agro_climatic_zone_intersections]
    if zone_codes:
        per_zone = {
            zc: compute_crop_knowledge_coverage(db, zone_code=zc, season_code=season_code)
            for zc in zone_codes
        }
    else:
        per_zone = {
            "unmapped": compute_crop_knowledge_coverage(db, zone_code=None, season_code=season_code)
        }
    return {
        "farm_id": farm_id,
        "resolved_zones": zone_codes,
        "missing_spatial_dimensions": typed_input.administrative_context.missing_spatial_dimensions,
        "coverage_by_zone": per_zone,
    }
