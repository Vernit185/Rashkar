"""
Extra Income Diversification Endpoints — Unified Rashkar + CropNet Integration.

Combines:
- Canonical 8-category diversification catalogue, farm-grounded matching, 3-scenario
  financial simulation, and side-by-side comparison (EnhancedIncomeEngine).
- Shared CropNet resource profile discovery & lifecycle routes (/profile, /discover, /plans)
  preserving both SavedIncomePlanModel and RashkarSavedIncomePlanModel workflows.
- Backward-compatible legacy endpoints (/opportunities, /match-opportunities,
  /calculate-scenario, /compare-opportunities).
"""

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cropnet.services.api.app.api.v1.endpoints.farms import _get_farm_and_verify_owner
from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user
from cropnet.services.api.app.models.rashkar_profiles import SavedIncomePlanModel
from cropnet.services.api.app.models.soil_and_farm import FarmModel as CropNetFarmModel
from cropnet.services.api.app.rashkar.models import (
    RashkarFarmerResourceProfileModel,
    RashkarSavedIncomePlanModel,
    now_utc_naive,
)
from cropnet.services.api.app.schemas.income import (
    CompareOpportunitiesPostRequest,
    DetailedOpportunityItem,
    FarmerResourceProfile,
    FarmResourceProfileUpdateRequest,
    FinancialScenarioSimulateRequest,
    FinancialScenarioSimulateResponse,
    OpportunityCategoryItem,
)
from cropnet.services.api.app.schemas.rashkar.income import (
    DiscoveredOpportunity,
    EnterpriseFinancialAnalysis,
    FarmerResourceProfile as RashkarFarmerResourceProfileSchema,
    OpportunityCatalogItem,
    OpportunityComparisonItem,
)
from cropnet.services.api.app.schemas.rashkar.shared_profile import SharedResourceProfileDTO
from cropnet.services.api.app.services.income.catalog import (
    ALL_OPPORTUNITIES_LIST,
    get_opportunity_by_id,
)
from cropnet.services.api.app.services.income.data_loader import (
    get_all_categories,
    get_all_raw_opportunities,
    get_raw_opportunity_by_id,
)
from cropnet.services.api.app.services.income.enhanced_engine import EnhancedIncomeEngine
from cropnet.services.api.app.services.rashkar.adapters import (
    MissingSharedContextError,
    build_income_engine_profile,
    build_shared_context_response,
    get_or_link_farmer_for_user,
    save_resource_profile_shared,
)
from cropnet.services.api.app.services.rashkar.income_engine import (
    IncomeEngine as RashkarIncomeEngine,
)
from cropnet.services.api.app.services.rashkar.income_knowledge_catalog import (
    get_opportunity_by_id as get_rashkar_opportunity_by_id,
)
from cropnet.services.api.app.services.rashkar.timezone import now_utc

router = APIRouter()


class ScenarioCalculateRequest(BaseModel):
    opportunity_id: str
    custom_budget_inr: float = Field(default=0.0, ge=0.0)
    available_labour_hours_day: float = Field(default=2.0, ge=0.0, le=16.0)
    available_land_acres: float = Field(default=0.0, ge=0.0)
    water_availability: str = Field(default="seasonal_canal")
    custom_assumptions: Optional[Dict[str, Any]] = None


class CompareOpportunitiesRequest(BaseModel):
    opportunity_ids: List[str]
    custom_budget_inr: float = Field(default=25000.0, ge=0.0)


class UnifiedSavePlanRequest(BaseModel):
    opportunity_id: str
    # Shared Rashkar lifecycle payload fields
    chosen_budget_inr: Optional[float] = Field(default=None, ge=0.0)
    # Enhanced web UI payload fields
    allocated_scale: float = Field(default=1.0, ge=0.0)
    scale_unit: str = Field(default="unit")
    custom_budget_inr: Optional[float] = Field(default=None, ge=0.0)
    projected_operating_surplus_inr: Optional[float] = None
    scenario_mode: str = Field(default="BASE")
    notes: Optional[str] = None


def _parse_farm_uuid(farm_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(farm_id))
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid farm ID format")


def _load_owned_farm_orm(farm_id: uuid.UUID, current_user: CurrentUser, db: Session) -> CropNetFarmModel:
    _get_farm_and_verify_owner(farm_id, current_user, db)
    db_farm = db.query(CropNetFarmModel).filter(CropNetFarmModel.id == str(farm_id)).first()
    if not db_farm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Farm {farm_id} not found")
    return db_farm


# -----------------------------------------------------------------------------
# 1. Opportunity Catalogue & Category Endpoints
# -----------------------------------------------------------------------------
@router.get("/categories", response_model=List[OpportunityCategoryItem])
def get_categories():
    """Returns the 8 canonical income diversification categories with opportunity counts."""
    cats = get_all_categories()
    raw_opps = get_all_raw_opportunities()

    counts: Dict[str, int] = {}
    for o in raw_opps:
        k = o.get("category", "")
        counts[k] = counts.get(k, 0) + 1

    return [
        OpportunityCategoryItem(
            key=c["key"],
            name=c["name"],
            tagline=c["tagline"],
            count=counts.get(c["key"], 0),
        )
        for c in cats
    ]


@router.get("/catalog", response_model=List[DetailedOpportunityItem])
def get_detailed_catalog(
    category: Optional[str] = Query(None, description="Category filter (e.g. CROP_DIVERSIFICATION, POULTRY)"),
    max_budget: Optional[float] = Query(None, description="Max budget in INR"),
    min_land: Optional[float] = Query(None, description="Max land required in acres"),
    water: Optional[str] = Query(None, description="Max water requirement (none, low, moderate, high)"),
    search: Optional[str] = Query(None, description="Search keyword in title or description"),
):
    """Retrieve all rich diversification opportunities with optional filters."""
    baseline_items = EnhancedIncomeEngine.match_opportunities_for_farm(
        {"calculated_area_acres": 5.0, "water_source": "reliable_year_round"},
        {"available_investment_inr": 100000.0, "available_diversification_acres": 1.0},
    )

    filtered = baseline_items
    if category and category.lower() != "all":
        filtered = [o for o in filtered if o.category.upper() == category.upper()]
    if max_budget is not None:
        filtered = [o for o in filtered if o.setup_investment_range.get("min_inr", 0) <= max_budget]
    if min_land is not None:
        filtered = [o for o in filtered if o.suitable_land_acres <= min_land]
    if water and water.lower() != "all":
        water_levels = {"none": 0, "very_low": 1, "low": 2, "moderate": 3, "high": 4}
        max_lvl = water_levels.get(water.lower(), 4)
        filtered = [o for o in filtered if water_levels.get(o.water_requirement.lower(), 2) <= max_lvl]
    if search:
        s = search.lower().strip()
        filtered = [
            o for o in filtered
            if s in o.name.lower() or s in o.farmer_friendly_description.lower() or s in o.business_model.lower()
        ]

    return filtered


@router.get("/details/{opportunity_id}", response_model=DetailedOpportunityItem)
def get_opportunity_details(opportunity_id: str):
    """Retrieve full structured operational details for a specific enterprise."""
    raw = get_raw_opportunity_by_id(opportunity_id)
    if not raw:
        raise HTTPException(status_code=404, detail=f"Opportunity '{opportunity_id}' not found.")

    items = EnhancedIncomeEngine.match_opportunities_for_farm(
        {"calculated_area_acres": 2.0},
        {"available_investment_inr": 50000.0},
    )
    for item in items:
        if item.opportunity_id == opportunity_id:
            return item

    raise HTTPException(status_code=404, detail=f"Opportunity '{opportunity_id}' not found.")


# -----------------------------------------------------------------------------
# 2. Farm-Specific Matching & Shared Resource Profile Endpoints
# -----------------------------------------------------------------------------
@router.get("/farms/{farm_id}/match", response_model=List[DetailedOpportunityItem])
def match_opportunities_for_farm_get(
    farm_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Evaluates farm context against diversification opportunities using deterministic rules."""
    farm_uuid = _parse_farm_uuid(farm_id)
    farm = _get_farm_and_verify_owner(farm_uuid, current_user, db)

    prof_row = (
        db.query(RashkarFarmerResourceProfileModel)
        .filter(
            RashkarFarmerResourceProfileModel.farm_id == str(farm_uuid),
            RashkarFarmerResourceProfileModel.owner_id == str(current_user.user_id),
        )
        .first()
    )

    profile_dict: Dict[str, Any] = {}
    if prof_row:
        profile_dict = {
            "available_diversification_acres": prof_row.available_land_acres,
            "available_investment_inr": prof_row.available_investment_inr,
            "monthly_operating_budget_inr": prof_row.monthly_operating_budget_inr,
            "water_source": prof_row.water_availability,
            "family_labor_hours_day": prof_row.family_labor_hours_day,
            "has_animal_shed": prof_row.has_animal_shed,
            "has_storage_room": prof_row.has_storage_room,
            "has_farm_pond": "pond" in str(prof_row.water_availability).lower(),
            "existing_equipment": prof_row.existing_assets or [],
            "existing_livestock": [prof_row.existing_livestock] if prof_row.existing_livestock else [],
        }

    return EnhancedIncomeEngine.match_opportunities_for_farm(farm, profile_dict)


@router.post("/farms/{farm_id}/match", response_model=List[DetailedOpportunityItem])
def match_opportunities_for_farm_post(
    farm_id: str,
    overrides: FarmResourceProfileUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Evaluates farm context with farmer-specified resource overrides (land, budget, water, etc.)."""
    farm_uuid = _parse_farm_uuid(farm_id)
    farm = _get_farm_and_verify_owner(farm_uuid, current_user, db)
    profile_dict = overrides.model_dump()
    return EnhancedIncomeEngine.match_opportunities_for_farm(farm, profile_dict)


@router.get("/farms/{farm_id}/profile", response_model=Dict[str, Any])
def get_farm_resource_profile(
    farm_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Returns unified farmer resource profile combining shared CropNet-prefilled DTO semantics
    (preserving null/unconfirmed status) with saved Rashkar resource profile fields.
    """
    farm_uuid = _parse_farm_uuid(farm_id)
    farm_dict = _get_farm_and_verify_owner(farm_uuid, current_user, db)
    db_farm = db.query(CropNetFarmModel).filter(CropNetFarmModel.id == str(farm_uuid)).first()

    dto_data: Dict[str, Any] = {"farm_id": str(farm_uuid), "profile_completed": False, "missing_fields": []}
    if db_farm is not None:
        shared_dto = build_shared_context_response(db=db, current_user=current_user, cropnet_farm=db_farm).resource_profile
        dto_data = shared_dto.model_dump()

    prof_row = (
        db.query(RashkarFarmerResourceProfileModel)
        .filter(
            RashkarFarmerResourceProfileModel.farm_id == str(farm_uuid),
            RashkarFarmerResourceProfileModel.owner_id == str(current_user.user_id),
        )
        .first()
    )

    total_acres = dto_data.get("total_farm_acres")
    if total_acres is None:
        raw_area = farm_dict.get("calculated_area_acres") or farm_dict.get("area_acres")
        total_acres = float(raw_area) if raw_area is not None else 0.0

    if prof_row:
        dto_data.update(
            {
                "farm_name": farm_dict.get("name"),
                "total_farm_acres": total_acres,
                "available_diversification_acres": prof_row.available_land_acres,
                "available_land_acres": prof_row.available_land_acres,
                "available_investment_inr": prof_row.available_investment_inr,
                "monthly_operating_budget_inr": prof_row.monthly_operating_budget_inr,
                "water_source": prof_row.water_availability,
                "water_availability": prof_row.water_availability,
                "family_labor_hours_day": prof_row.family_labor_hours_day,
                "has_animal_shed": prof_row.has_animal_shed,
                "has_storage_room": prof_row.has_storage_room,
                "has_farm_pond": "pond" in str(prof_row.water_availability or "").lower(),
                "existing_equipment": prof_row.existing_assets or [],
                "existing_livestock": [prof_row.existing_livestock] if prof_row.existing_livestock and prof_row.existing_livestock != "none" else [],
                "preferred_category": prof_row.category_preference or "all",
            }
        )
    else:
        avail_land = dto_data.get("available_land_acres")
        if avail_land is None:
            avail_land = min(0.5, total_acres) if total_acres else 0.0
        water_val = dto_data.get("water_availability") or farm_dict.get("water_source")
        dto_data.update(
            {
                "farm_name": farm_dict.get("name"),
                "total_farm_acres": total_acres,
                "available_diversification_acres": avail_land,
                "water_source": water_val,
                "has_farm_pond": "pond" in str(water_val or "").lower(),
                "existing_equipment": dto_data.get("existing_assets") or [],
                "existing_livestock": [dto_data["existing_livestock"]] if isinstance(dto_data.get("existing_livestock"), str) and dto_data.get("existing_livestock") else [],
                "preferred_category": dto_data.get("category_preference") or "all",
            }
        )

    return dto_data


@router.put("/farms/{farm_id}/profile", response_model=SharedResourceProfileDTO)
def save_farm_resource_profile_put(
    farm_id: uuid.UUID,
    profile: RashkarFarmerResourceProfileSchema,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save farmer resources once into shared profile tables for reuse across features."""
    db_farm = _load_owned_farm_orm(farm_id, current_user, db)
    return save_resource_profile_shared(db=db, current_user=current_user, cropnet_farm=db_farm, profile=profile)


@router.post("/farms/{farm_id}/profile", response_model=Dict[str, Any])
def save_farm_resource_profile(
    farm_id: str,
    profile_data: FarmResourceProfileUpdateRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persists or updates the farmer's diversification resource profile."""
    farm_uuid = _parse_farm_uuid(farm_id)
    _get_farm_and_verify_owner(farm_uuid, current_user, db)

    prof_row = (
        db.query(RashkarFarmerResourceProfileModel)
        .filter(
            RashkarFarmerResourceProfileModel.farm_id == str(farm_uuid),
            RashkarFarmerResourceProfileModel.owner_id == str(current_user.user_id),
        )
        .first()
    )

    if not prof_row:
        prof_row = RashkarFarmerResourceProfileModel(
            farm_id=str(farm_uuid),
            owner_id=str(current_user.user_id),
        )
        db.add(prof_row)

    prof_row.available_land_acres = profile_data.available_diversification_acres
    prof_row.available_investment_inr = profile_data.available_investment_inr
    prof_row.monthly_operating_budget_inr = profile_data.monthly_operating_budget_inr
    prof_row.water_availability = profile_data.water_source
    prof_row.family_labor_hours_day = profile_data.family_labor_hours_day
    prof_row.has_animal_shed = profile_data.has_animal_shed
    prof_row.has_storage_room = profile_data.has_storage_room
    prof_row.existing_assets = profile_data.existing_equipment
    prof_row.existing_livestock = profile_data.existing_livestock[0] if profile_data.existing_livestock else "none"
    prof_row.category_preference = profile_data.preferred_category or "all"
    prof_row.updated_at_utc = now_utc_naive()

    db.commit()
    db.refresh(prof_row)

    return {"status": "SUCCESS", "message": "Farm resource profile updated successfully."}


@router.post("/farms/{farm_id}/discover", response_model=List[DiscoveredOpportunity])
def discover_farm_opportunities(
    farm_id: uuid.UUID,
    profile_override: Optional[RashkarFarmerResourceProfileSchema] = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Discover farm-grounded opportunities using registered CropNet farm + shared farmer resources."""
    db_farm = _load_owned_farm_orm(farm_id, current_user, db)
    try:
        profile = build_income_engine_profile(
            db=db,
            current_user=current_user,
            cropnet_farm=db_farm,
            override=profile_override,
        )
    except MissingSharedContextError as mce:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "MISSING_RESOURCE_PROFILE", "message": mce.message, "missing_fields": mce.missing_fields},
        )
    return RashkarIncomeEngine.match_opportunities(profile)


# -----------------------------------------------------------------------------
# 3. Financial Simulation & Comparison Endpoints
# -----------------------------------------------------------------------------
@router.post("/simulate", response_model=FinancialScenarioSimulateResponse)
def simulate_scenario(request: FinancialScenarioSimulateRequest):
    """Simulates financial outcomes across LOW, BASE, and HIGH scenarios with editable parameters."""
    return EnhancedIncomeEngine.simulate_financial_scenario(request)


@router.post("/compare", response_model=List[Dict[str, Any]])
def compare_opportunities_endpoint(request: CompareOpportunitiesPostRequest):
    """Produces side-by-side comparison matrix for 2 or 3 selected enterprises."""
    if not request.opportunity_ids:
        raise HTTPException(status_code=400, detail="Must provide at least one opportunity ID.")
    return EnhancedIncomeEngine.compare_selected_opportunities(
        request.opportunity_ids,
        request.allocated_acres,
        request.available_budget_inr,
    )


# -----------------------------------------------------------------------------
# 4. Saved Farm Business Plans Endpoints
# -----------------------------------------------------------------------------
@router.get("/plans", response_model=List[Dict[str, Any]])
def get_saved_farm_plans_query(
    farm_id: Optional[str] = Query(None),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieves saved diversification plans with optional farm_id filter."""
    if not farm_id:
        return []
    return get_saved_farm_plans(farm_id=farm_id, current_user=current_user, db=db)


@router.get("/farms/{farm_id}/plans", response_model=List[Dict[str, Any]])
def get_saved_farm_plans(
    farm_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieves all saved diversification business plans across Rashkar & shared plan tables."""
    farm_uuid = _parse_farm_uuid(farm_id)
    _get_farm_and_verify_owner(farm_uuid, current_user, db)

    rashkar_rows = (
        db.query(RashkarSavedIncomePlanModel)
        .filter(
            RashkarSavedIncomePlanModel.farm_id == str(farm_uuid),
            RashkarSavedIncomePlanModel.owner_id == str(current_user.user_id),
        )
        .order_by(RashkarSavedIncomePlanModel.created_at_utc.desc())
        .all()
    )

    shared_rows = (
        db.query(SavedIncomePlanModel)
        .filter(SavedIncomePlanModel.farm_id == str(farm_uuid))
        .order_by(SavedIncomePlanModel.created_at_utc.desc())
        .all()
    )

    items_by_id: Dict[str, Dict[str, Any]] = {}
    for r in shared_rows:
        items_by_id[r.plan_id] = {
            "plan_id": r.plan_id,
            "farmer_id": r.farmer_id,
            "farm_id": r.farm_id,
            "opportunity_id": r.opportunity_id,
            "opportunity_title": r.opportunity_title,
            "category": r.category,
            "chosen_budget_inr": r.chosen_budget_inr,
            "projected_annual_profit_inr": r.projected_annual_profit_inr,
            "projected_operating_surplus_inr": r.projected_annual_profit_inr,
            "projected_annual_savings_inr": r.projected_annual_savings_inr,
            "payback_months": r.payback_months,
            "break_even_reached": r.break_even_reached,
            "notes": r.notes,
            "created_at_utc": r.created_at_utc.isoformat() if r.created_at_utc else "",
        }

    for r in rashkar_rows:
        items_by_id.setdefault(
            r.plan_id,
            {
                "plan_id": r.plan_id,
                "farm_id": r.farm_id,
                "opportunity_id": r.opportunity_id,
                "opportunity_title": r.opportunity_title,
                "category": r.category,
                "chosen_budget_inr": r.chosen_budget_inr,
                "projected_annual_profit_inr": r.projected_annual_profit_inr,
                "projected_operating_surplus_inr": r.projected_annual_profit_inr,
                "projected_annual_savings_inr": r.projected_annual_savings_inr,
                "payback_months": r.payback_months,
                "break_even_reached": r.break_even_reached,
                "notes": r.notes,
                "created_at_utc": r.created_at_utc.isoformat() if r.created_at_utc else "",
            },
        )

    return sorted(items_by_id.values(), key=lambda x: x["created_at_utc"], reverse=True)


@router.post("/farms/{farm_id}/plans", response_model=Dict[str, Any])
def save_farm_plan(
    farm_id: str,
    plan_data: UnifiedSavePlanRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Saves a personalized business plan scenario, supporting both shared Rashkar and web payloads."""
    farm_uuid = _parse_farm_uuid(farm_id)
    db_farm = _load_owned_farm_orm(farm_uuid, current_user, db)

    budget_inr = (
        plan_data.chosen_budget_inr
        if plan_data.chosen_budget_inr is not None
        else (plan_data.custom_budget_inr or 0.0)
    )
    opp = get_rashkar_opportunity_by_id(plan_data.opportunity_id) or get_opportunity_by_id(plan_data.opportunity_id)
    raw = get_raw_opportunity_by_id(plan_data.opportunity_id)

    if opp is None and raw is None:
        raise HTTPException(status_code=404, detail="Opportunity not found.")

    plan_id = f"plan_{uuid.uuid4().hex[:12]}"
    created_ts = now_utc()
    created_naive = now_utc_naive()

    title = (opp.title if opp else raw.get("name", "Agricultural Enterprise"))
    cat = (opp.category if opp else raw.get("category", "CROP_DIVERSIFICATION"))

    farmer_id: Optional[str] = None
    annual_profit = float(plan_data.projected_operating_surplus_inr or 0.0)
    annual_savings = 0.0
    payback_months: Optional[float] = 12.0 if annual_profit > 0 else None
    break_even = annual_profit > 0

    if opp is not None:
        fin = RashkarIncomeEngine.calculate_enterprise_financials(plan_data.opportunity_id, budget_inr)
        annual_profit = fin.calculated_net_profit_annual_inr
        annual_savings = fin.calculated_annual_savings_inr
        payback_months = fin.calculated_break_even_months
        break_even = fin.break_even_reached
        farmer = get_or_link_farmer_for_user(db, current_user, farm=db_farm, create_if_missing=True)
        farmer_id = farmer.farmer_id
        shared_plan = SavedIncomePlanModel(
            plan_id=plan_id,
            farmer_id=farmer_id,
            farm_id=str(farm_uuid),
            opportunity_id=plan_data.opportunity_id,
            opportunity_title=title,
            category=cat,
            chosen_budget_inr=budget_inr,
            projected_annual_profit_inr=annual_profit,
            projected_annual_savings_inr=annual_savings,
            payback_months=payback_months,
            break_even_reached=break_even,
            notes=plan_data.notes,
            created_at_utc=created_ts,
        )
        db.add(shared_plan)

    notes_text = (
        plan_data.notes
        or f"Scale: {plan_data.allocated_scale} {plan_data.scale_unit} ({plan_data.scenario_mode} scenario)"
    )
    rashkar_plan = RashkarSavedIncomePlanModel(
        plan_id=plan_id,
        owner_id=str(current_user.user_id),
        farm_id=str(farm_uuid),
        opportunity_id=plan_data.opportunity_id,
        opportunity_title=title,
        category=cat,
        chosen_budget_inr=budget_inr,
        projected_annual_profit_inr=annual_profit,
        projected_annual_savings_inr=annual_savings,
        payback_months=payback_months,
        break_even_reached=break_even,
        notes=notes_text,
        created_at_utc=created_naive,
    )
    db.add(rashkar_plan)
    db.commit()

    return {
        "status": "SUCCESS",
        "message": "Business plan saved successfully.",
        "plan_id": plan_id,
        "farmer_id": farmer_id,
        "farm_id": str(farm_uuid),
        "opportunity_id": plan_data.opportunity_id,
        "opportunity_title": title,
        "category": cat,
        "chosen_budget_inr": budget_inr,
        "projected_annual_profit_inr": annual_profit,
        "projected_operating_surplus_inr": annual_profit,
        "projected_annual_savings_inr": annual_savings,
        "payback_months": payback_months,
        "break_even_reached": break_even,
        "notes": notes_text,
        "created_at_utc": created_ts.isoformat(),
    }


@router.delete("/farms/{farm_id}/plans/{plan_id}", response_model=Dict[str, Any])
def delete_farm_plan(
    farm_id: str,
    plan_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a saved business plan from whichever persistence table holds it."""
    farm_uuid = _parse_farm_uuid(farm_id)
    _get_farm_and_verify_owner(farm_uuid, current_user, db)

    rashkar_plan = (
        db.query(RashkarSavedIncomePlanModel)
        .filter(
            RashkarSavedIncomePlanModel.plan_id == plan_id,
            RashkarSavedIncomePlanModel.farm_id == str(farm_uuid),
            RashkarSavedIncomePlanModel.owner_id == str(current_user.user_id),
        )
        .first()
    )
    shared_plan = (
        db.query(SavedIncomePlanModel)
        .filter(
            SavedIncomePlanModel.plan_id == plan_id,
            SavedIncomePlanModel.farm_id == str(farm_uuid),
        )
        .first()
    )

    if not rashkar_plan and not shared_plan:
        raise HTTPException(status_code=404, detail="Saved plan not found.")

    if rashkar_plan:
        db.delete(rashkar_plan)
    if shared_plan:
        db.delete(shared_plan)
    db.commit()

    return {
        "status": "SUCCESS",
        "deleted": True,
        "plan_id": plan_id,
        "message": "Plan deleted successfully.",
    }


# -----------------------------------------------------------------------------
# 5. Backward Compatible Legacy Endpoints (Maintained)
# -----------------------------------------------------------------------------
@router.get("/opportunities", response_model=List[OpportunityCatalogItem])
def get_opportunities(
    category: Optional[str] = Query(None),
    crop_code: Optional[str] = Query(None),
    max_budget: Optional[float] = Query(None),
):
    """Legacy endpoint: returns canonical diversification opportunities."""
    opps = ALL_OPPORTUNITIES_LIST
    if category and category != "all":
        opps = [o for o in opps if o.category.lower() == category.lower()]
    if crop_code and crop_code != "all":
        opps = [
            o for o in opps
            if not o.target_crops or "all" in o.target_crops or crop_code.lower() in [c.lower() for c in o.target_crops]
        ]
    if max_budget is not None:
        opps = [o for o in opps if o.min_investment_inr <= max_budget]
    return opps


@router.get("/opportunities/{opportunity_id}", response_model=OpportunityCatalogItem)
def get_single_opportunity(opportunity_id: str):
    """Legacy endpoint: retrieve opportunity definition by ID."""
    opp = get_opportunity_by_id(opportunity_id) or get_rashkar_opportunity_by_id(opportunity_id)
    if not opp:
        raise HTTPException(status_code=404, detail=f"Opportunity with ID '{opportunity_id}' not found.")
    return opp


@router.post("/match-opportunities", response_model=List[DiscoveredOpportunity])
def match_opportunities_to_farmer(profile: RashkarFarmerResourceProfileSchema):
    """Legacy endpoint: discover and rank opportunities against farmer resources."""
    return RashkarIncomeEngine.match_opportunities(profile)


@router.post("/calculate-scenario", response_model=EnterpriseFinancialAnalysis)
def calculate_income_scenario(request: ScenarioCalculateRequest):
    """Legacy endpoint: 3-scenario financial simulation with monthly cash flows."""
    opp = get_opportunity_by_id(request.opportunity_id) or get_rashkar_opportunity_by_id(request.opportunity_id)
    if not opp:
        raise HTTPException(status_code=404, detail=f"Opportunity with ID '{request.opportunity_id}' not found.")
    return RashkarIncomeEngine.calculate_enterprise_financials(
        opportunity_id=request.opportunity_id,
        custom_budget_inr=request.custom_budget_inr,
        water_availability=request.water_availability,
    )


@router.post("/compare-opportunities", response_model=List[OpportunityComparisonItem])
def compare_selected_opportunities(request: CompareOpportunitiesRequest):
    """Legacy endpoint: side-by-side comparison of selected enterprises."""
    if not request.opportunity_ids:
        raise HTTPException(status_code=400, detail="Must provide at least one opportunity ID.")
    return RashkarIncomeEngine.compare_opportunities(request.opportunity_ids, request.custom_budget_inr)
