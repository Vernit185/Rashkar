"""Typed Phase 4 Deterministic Crop Recommendation Engine schemas."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CriterionStatus(str, Enum):
    OPTIMAL = "optimal"
    ACCEPTABLE = "acceptable"
    MARGINAL = "marginal"
    VIOLATED = "violated"
    UNKNOWN = "unknown"


class SuitabilityState(str, Enum):
    SUITABLE = "suitable"
    CONDITIONAL = "conditional"
    UNSUITABLE = "unsuitable"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class EvidenceConfidenceLevel(str, Enum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    INSUFFICIENT = "insufficient"


class ObservationOrigin(str, Enum):
    LABORATORY_MEASURED = "laboratory_measured"
    MAPPED_OBSERVATION = "mapped_observation"
    FARMER_REPORTED = "farmer_reported"
    DERIVED_SPATIAL = "derived_spatial"
    UNKNOWN = "unknown"


class AdministrativeContextInput(BaseModel):
    state: Optional[str] = "Maharashtra"
    district: Optional[str] = None
    taluka: Optional[str] = None
    village: Optional[str] = None
    coverage_status: str = "unverified"
    boundary_ambiguous: bool = False
    is_spatial_verified: bool = False
    missing_spatial_dimensions: List[str] = Field(default_factory=list)


class ZoneIntersectionInput(BaseModel):
    zone_code: str
    zone_name: Optional[str] = None
    zone_label: Optional[str] = None
    area_hectares: float = 0.0
    area_acres: float = 0.0
    percentage_of_farm_mapped_area: Optional[float] = None
    containment_status: str = "point_covered"
    source_provenance: Optional[str] = None
    dataset_version: Optional[str] = None
    licence: Optional[str] = None
    soil_mapping_unit_code: Optional[str] = None
    smu_texture_class: Optional[str] = None
    smu_depth_class: Optional[str] = None
    smu_drainage_class: Optional[str] = None


class SoilMappingUnitInput(BaseModel):
    unit_code: str
    unit_name: Optional[str] = None
    soil_series: Optional[str] = None
    texture_class: Optional[str] = None
    depth_class: Optional[str] = None
    drainage_class: Optional[str] = None
    spatial_scale: Optional[str] = None
    area_hectares: float = 0.0
    percentage_of_farm_mapped_area: Optional[float] = None
    source_provenance: Optional[str] = None
    dataset_version: Optional[str] = None


class LaboratorySoilObservations(BaseModel):
    origin: ObservationOrigin = ObservationOrigin.LABORATORY_MEASURED
    soil_ph: Optional[float] = Field(None, ge=3.0, le=11.0)
    organic_carbon_pct: Optional[float] = Field(None, ge=0.0, le=15.0)
    electrical_conductivity_ds_m: Optional[float] = Field(None, ge=0.0, le=30.0)
    soil_texture: Optional[str] = None
    soil_depth_cm: Optional[float] = Field(None, ge=0.0, le=300.0)
    drainage: Optional[str] = None
    available_nitrogen_kg_ha: Optional[float] = Field(None, ge=0.0, le=1000.0)
    available_phosphorus_kg_ha: Optional[float] = Field(None, ge=0.0, le=200.0)
    available_potassium_kg_ha: Optional[float] = Field(None, ge=0.0, le=1500.0)
    laboratory_name: Optional[str] = None
    measurement_date: Optional[str] = None
    report_id: Optional[str] = None
    is_laboratory_measurement: bool = True


class MappedSoilObservations(BaseModel):
    origin: ObservationOrigin = ObservationOrigin.MAPPED_OBSERVATION
    source: str = "ISRIC SoilGrids 2.0"
    spatial_resolution: str = "250m"
    depth_interval: str = "0-5cm"
    is_prediction: bool = True
    is_laboratory_measurement: bool = False
    retrieved_at: Optional[str] = None
    uncertainty_note: Optional[str] = None
    soil_ph: Optional[float] = Field(None, ge=3.0, le=11.0)
    clay_pct: Optional[float] = Field(None, ge=0.0, le=100.0)
    sand_pct: Optional[float] = Field(None, ge=0.0, le=100.0)
    silt_pct: Optional[float] = Field(None, ge=0.0, le=100.0)
    soc_pct: Optional[float] = Field(None, ge=0.0, le=15.0)
    texture_class: Optional[str] = None
    depth_class: Optional[str] = None
    drainage_class: Optional[str] = None


class FarmerSoilObservations(BaseModel):
    origin: ObservationOrigin = ObservationOrigin.FARMER_REPORTED
    soil_texture: Optional[str] = None
    soil_depth_cm: Optional[float] = Field(None, ge=0.0, le=300.0)
    drainage: Optional[str] = None
    subsoil_hardpan: Optional[bool] = None
    standing_water_days: Optional[int] = Field(None, ge=0, le=60)
    water_table_depth_m: Optional[float] = Field(None, ge=0.0, le=100.0)


class SoilObservationBundle(BaseModel):
    laboratory: Optional[LaboratorySoilObservations] = None
    mapped: Optional[MappedSoilObservations] = None
    farmer_reported: Optional[FarmerSoilObservations] = None


class ClimateContextInput(BaseModel):
    origin: ObservationOrigin = ObservationOrigin.UNKNOWN
    is_available: bool = False
    source: Optional[str] = None
    period_description: Optional[str] = None
    observed_at: Optional[str] = None
    annual_rainfall_mm: Optional[float] = Field(None, ge=0.0, le=6000.0)
    monsoon_rainfall_mm: Optional[float] = Field(None, ge=0.0, le=6000.0)
    sowing_window_rain_mm: Optional[float] = Field(None, ge=0.0, le=1000.0)
    mean_temperature_c: Optional[float] = None
    min_temperature_c: Optional[float] = None
    max_temperature_c: Optional[float] = None
    forecast_max_temp_c: Optional[float] = None


class IrrigationWaterContextInput(BaseModel):
    availability_origin: ObservationOrigin = ObservationOrigin.UNKNOWN
    irrigation_available: Optional[bool] = None
    irrigation_source_type: Optional[str] = None
    seasonal_availability: Optional[str] = None
    reliability: Optional[str] = None
    irrigation_method: Optional[str] = None
    daily_available_hours: Optional[float] = Field(None, ge=0.0, le=24.0)
    alternative_summer_irrigation: Optional[str] = None

    # Water quality parameters (strictly separated from availability, units preserved)
    quality_origin: ObservationOrigin = ObservationOrigin.UNKNOWN
    is_water_lab_tested: Optional[bool] = None
    water_measurement_date: Optional[str] = None
    water_source_name: Optional[str] = None
    water_ec_ds_m: Optional[float] = Field(None, ge=0.0, le=25.0)
    water_sar: Optional[float] = Field(None, ge=0.0, le=100.0)
    water_rsc_meq_l: Optional[float] = Field(None, ge=-20.0, le=50.0)
    water_ph: Optional[float] = Field(None, ge=3.0, le=11.0)
    water_boron_mg_l: Optional[float] = Field(None, ge=0.0, le=50.0)
    water_nitrate_mg_l: Optional[float] = Field(None, ge=0.0, le=1000.0)
    water_chloride_meq_l: Optional[float] = Field(None, ge=0.0, le=200.0)
    water_tds_mg_l: Optional[float] = Field(None, ge=0.0, le=25000.0)


class CroppingHistoryInput(BaseModel):
    origin: ObservationOrigin = ObservationOrigin.FARMER_REPORTED
    previous_crop: Optional[str] = None
    previous_crop_season: Optional[str] = None
    target_bahar: Optional[str] = None
    orchard_age_years: Optional[int] = Field(None, ge=0, le=60)


class TypedAnalysisInput(BaseModel):
    """Authoritative typed analysis input for the Phase 4 deterministic engine."""

    farm_id: Optional[str] = None
    owner_id: Optional[str] = None
    analysis_date: date = Field(default_factory=date.today)
    geometry: Optional[Dict[str, Any]] = None
    geometry_type: Optional[str] = None
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    declared_area_hectares: Optional[float] = Field(None, ge=0.0)
    calculated_area_hectares: Optional[float] = Field(None, ge=0.0)
    area_provenance: Optional[str] = None

    administrative_context: AdministrativeContextInput = Field(default_factory=AdministrativeContextInput)
    agro_climatic_zone_intersections: List[ZoneIntersectionInput] = Field(default_factory=list)
    soil_mapping_units: List[SoilMappingUnitInput] = Field(default_factory=list)
    soil_observations: SoilObservationBundle = Field(default_factory=SoilObservationBundle)
    climate_context: ClimateContextInput = Field(default_factory=ClimateContextInput)
    irrigation_water: IrrigationWaterContextInput = Field(default_factory=IrrigationWaterContextInput)

    manual_season_code: Optional[str] = None
    cropping_history: CroppingHistoryInput = Field(default_factory=CroppingHistoryInput)
    target_crops: Optional[List[str]] = None
    parent_run_id: Optional[str] = None


class RecommendationEvaluateRequest(BaseModel):
    """REST payload to run deterministic crop recommendation evaluation."""

    farm_id: Optional[str] = None
    analysis_date: Optional[date] = None
    manual_season_code: Optional[str] = None
    target_crops: Optional[List[str]] = None
    parent_run_id: Optional[str] = None

    # Optional inline overrides / progressive farmer answers (never mutates DB lab records)
    farmer_inputs: Optional[Dict[str, Any]] = None
    analysis_input_override: Optional[TypedAnalysisInput] = None
    include_live_soil_raster: bool = False


class CriterionEvaluation(BaseModel):
    criterion_key: str
    sub_parameter: Optional[str] = None
    status: CriterionStatus
    observed_value: Any = None
    observed_unit: Optional[str] = None
    observed_origin: ObservationOrigin = ObservationOrigin.UNKNOWN
    threshold_or_range: Optional[str] = None
    threshold_unit: Optional[str] = None
    source_id: Optional[str] = None
    page_or_table_ref: Optional[str] = None
    evidence_tier: Optional[str] = None
    is_hard_constraint: bool = False
    geographic_applicability: Optional[str] = None
    explanation: str
    mitigation: Optional[str] = None


class RequiredFarmerInput(BaseModel):
    field_key: str
    label: str
    field_type: str  # boolean | choice | number | string
    allowed_values: Optional[List[str]] = None
    unit: Optional[str] = None
    reason: str
    affected_crops: List[str] = Field(default_factory=list)


class ZoneSubfieldEvaluation(BaseModel):
    zone_code: Optional[str] = None
    zone_name: Optional[str] = None
    soil_mapping_unit_code: Optional[str] = None
    area_hectares: float = 0.0
    area_percent: float = 0.0
    suitability_state: SuitabilityState
    criteria: List[CriterionEvaluation] = Field(default_factory=list)
    hard_constraint_violations: List[str] = Field(default_factory=list)
    marginal_reasons: List[str] = Field(default_factory=list)
    unresolved_reasons: List[str] = Field(default_factory=list)


class EvidenceConfidenceAssessment(BaseModel):
    level: EvidenceConfidenceLevel
    factors: Dict[str, Any] = Field(default_factory=dict)
    explanation: str


class AreaSuitabilitySummary(BaseModel):
    suitable_area_percent: float = 0.0
    conditional_marginal_area_percent: float = 0.0
    unsuitable_area_percent: float = 0.0
    unevaluated_area_percent: float = 0.0


class CropRecommendationCandidate(BaseModel):
    canonical_crop_code: str
    english_name: str
    scientific_name: str
    marathi_name: Optional[str] = None
    category: str
    cycle_type: str
    rank: Optional[int] = None
    suitability_state: SuitabilityState
    evidence_confidence: EvidenceConfidenceAssessment
    criteria: List[CriterionEvaluation] = Field(default_factory=list)
    hard_constraint_violations: List[str] = Field(default_factory=list)
    mitigation_requirements: List[str] = Field(default_factory=list)
    missing_farmer_inputs: List[str] = Field(default_factory=list)
    missing_institutional_knowledge: List[str] = Field(default_factory=list)
    subfield_evaluations: List[ZoneSubfieldEvaluation] = Field(default_factory=list)
    area_summary: AreaSuitabilitySummary = Field(default_factory=AreaSuitabilitySummary)
    approved_varieties_count: int = 0
    source_citations: List[Dict[str, Any]] = Field(default_factory=list)
    ranking_key_breakdown: Dict[str, Any] = Field(default_factory=dict)
    explanation: str


class SeasonContextSummary(BaseModel):
    selected_season: Optional[str] = None
    derived_season: Optional[str] = None
    effective_season: Optional[str] = None
    derivation_status: str  # manual_selected | calendar_derived | unavailable
    calendar_source: Optional[str] = None
    note: str


class RecommendationRunResponse(BaseModel):
    run_id: str
    parent_run_id: Optional[str] = None
    farm_id: Optional[str] = None
    evaluated_at: datetime
    analysis_date: date
    engine_version: str
    knowledge_snapshot_version: str
    input_hash: str
    evidence_snapshot_hash: str

    season_context: SeasonContextSummary
    spatial_summary: Dict[str, Any] = Field(default_factory=dict)

    ranked_recommendations: List[CropRecommendationCandidate] = Field(default_factory=list)
    hard_excluded_candidates: List[CropRecommendationCandidate] = Field(default_factory=list)
    insufficient_evidence_candidates: List[CropRecommendationCandidate] = Field(default_factory=list)

    required_farmer_inputs: List[RequiredFarmerInput] = Field(default_factory=list)
    unresolved_crop_aliases: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_gate_summary: Dict[str, Any] = Field(default_factory=dict)
    governance_notice: str = (
        "Deterministic agronomic suitability is governed strictly by approved Phase 3 crop knowledge and verified spatial/lab observations. "
        "It does not include economic profitability ranking, market price forecasts, ML scores, or yield predictions."
    )


class RecommendationHistoryItem(BaseModel):
    run_id: str
    parent_run_id: Optional[str] = None
    farm_id: Optional[str] = None
    evaluated_at: datetime
    analysis_date: date
    engine_version: str
    knowledge_snapshot_version: str
    season_code: Optional[str] = None
    ranked_count: int
    excluded_count: int
    insufficient_evidence_count: int
    top_crops: List[str] = Field(default_factory=list)
