"""Authoritative Phase 4 Deterministic Agronomic Crop Recommendation Engine."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from cropnet.services.api.app.models.crop_knowledge_base import (
    CropKnowledgeConflictModel,
    CropKnowledgeCycleModel,
    CropKnowledgeFactModel,
    CropRotationIntercroppingModel,
    CropVarietyModel,
)
from cropnet.services.api.app.models.data_foundation import (
    DataSourceRegistryModel,
    DatasetVersionModel,
)
from cropnet.services.api.app.models.recommendations import RecommendationRunModel
from cropnet.services.api.app.schemas.recommendations import (
    AreaSuitabilitySummary,
    CriterionEvaluation,
    CriterionStatus,
    CropRecommendationCandidate,
    EvidenceConfidenceAssessment,
    EvidenceConfidenceLevel,
    ObservationOrigin,
    RecommendationHistoryItem,
    RecommendationRunResponse,
    RequiredFarmerInput,
    SeasonContextSummary,
    SuitabilityState,
    TypedAnalysisInput,
    ZoneSubfieldEvaluation,
)
from cropnet.services.api.app.services.crop_knowledge.canonical_registry import (
    CANONICAL_CROP_BY_CODE,
    MAHARASHTRA_CANONICAL_CROPS,
    resolve_canonical_crop_id,
)
from cropnet.services.api.app.services.crop_knowledge.unified_service import (
    ensure_unified_catalogue_seeded,
)

logger = logging.getLogger(__name__)

ENGINE_VERSION = "cropnet-deterministic-v4.0.0"

_FARMER_INPUT_DEFS: Dict[str, Dict[str, Any]] = {
    "manual_season_selection": {
        "label": "Target Cropping Season",
        "field_type": "choice",
        "allowed_values": ["kharif", "rabi", "summer"],
        "unit": None,
        "reason": "Verified location-specific seasonal calendar is unavailable for automatic season derivation.",
    },
    "target_bahar": {
        "label": "Target Bahar Regulation Cycle",
        "field_type": "choice",
        "allowed_values": ["mrig_bahar", "hasta_bahar", "ambia_bahar", "perennial_continuous"],
        "unit": None,
        "reason": "Required to evaluate perennial horticultural Bahar timing separately from annual seasons.",
    },
    "irrigation_available": {
        "label": "Irrigation Water Availability",
        "field_type": "boolean",
        "allowed_values": ["true", "false"],
        "unit": None,
        "reason": "Needed to verify whether the crop's water/irrigation requirements can be met.",
    },
    "irrigation_reliability": {
        "label": "Irrigation Source Reliability",
        "field_type": "choice",
        "allowed_values": ["reliable", "moderate", "intermittent", "unreliable"],
        "unit": None,
        "reason": "Needed to verify dry-spell and peak-demand water reliability.",
    },
    "previous_crop": {
        "label": "Previous Crop Grown on Plot",
        "field_type": "string",
        "allowed_values": None,
        "unit": None,
        "reason": "Needed to evaluate verified crop rotation, nutrient carry-over, and pest/disease risk.",
    },
    "soil_drainage": {
        "label": "Observed Field Drainage",
        "field_type": "choice",
        "allowed_values": ["Well-drained", "Moderate", "Poor / Waterlogged"],
        "unit": None,
        "reason": "Observed surface/subsurface drainage is needed where approved soil drainage rules apply.",
    },
    "soil_depth_cm": {
        "label": "Observed Soil Depth",
        "field_type": "number",
        "allowed_values": None,
        "unit": "cm",
        "reason": "Soil depth is needed where crop-specific rooting depth rules apply.",
    },
    "soil_texture": {
        "label": "Observed Soil Texture",
        "field_type": "choice",
        "allowed_values": ["Sandy loam", "Loam", "Clay loam", "Medium black", "Deep black / Vertisol", "Heavy clay", "Light soil"],
        "unit": None,
        "reason": "Field soil texture helps evaluate verified crop soil compatibility.",
    },
    "farm_area_hectares": {
        "label": "Declared Farm Area",
        "field_type": "number",
        "allowed_values": None,
        "unit": "hectares",
        "reason": "Needed when polygon area is unavailable and crop-specific area constraints apply.",
    },
}


@dataclass
class _SubAreaSpec:
    zone_code: Optional[str]
    zone_name: Optional[str]
    smu_code: Optional[str]
    area_hectares: float
    area_percent: float
    smu_texture: Optional[str] = None
    smu_depth: Optional[str] = None
    smu_drainage: Optional[str] = None
    is_unmapped_area: bool = False


def _canonical_json_hash(payload: Any) -> str:
    serialized = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _normalize_season_code(raw: Optional[str]) -> Optional[str]:
    if not raw or not raw.strip():
        return None
    s = raw.strip().lower().replace("-", "_")
    if "kharif" in s:
        return "kharif"
    if "rabi" in s:
        return "rabi"
    if "summer" in s or "zaid" in s:
        return "summer"
    if "adsali" in s:
        return "adsali"
    if "pre_seasonal" in s or "preseasonal" in s:
        return "pre_seasonal"
    if "suru" in s:
        return "suru"
    if "mrig" in s:
        return "mrig_bahar"
    if "hasta" in s:
        return "hasta_bahar"
    if "ambi" in s or "ambe" in s:
        return "ambia_bahar"
    if "perennial" in s or "continuous" in s:
        return "perennial_continuous"
    if "annual" in s or "whole_year" in s:
        return "annual"
    return s


def _normalize_unit_family(unit: Optional[str]) -> Optional[str]:
    if not unit:
        return None
    u = unit.strip().lower()
    if u in ("ds/m", "ms/cm", "dsm-1", "ds m-1"):
        return "ds/m"
    if u in ("mg/l", "ppm", "mg l-1", "mg/liter"):
        return "mg/l"
    if u in ("meq/l", "me/l", "meql", "meq l-1"):
        return "meq/l"
    if u in ("ph", "unitless", "ratio"):
        return u
    if u in ("mm", "millimeters"):
        return "mm"
    if u in ("c", "degc", "°c", "celsius"):
        return "degc"
    if u in ("cm",):
        return "cm"
    if u in ("ha", "hectare", "hectares"):
        return "ha"
    if u in ("kg/ha", "kg ha-1"):
        return "kg/ha"
    if u in ("%", "pct", "percent"):
        return "%"
    return u


def _units_compatible(observed_unit: Optional[str], threshold_unit: Optional[str]) -> bool:
    if not threshold_unit or not observed_unit:
        return True
    f1 = _normalize_unit_family(observed_unit)
    f2 = _normalize_unit_family(threshold_unit)
    if f1 == f2:
        return True
    if {f1, f2} <= {"ph", "unitless"}:
        return True
    return False


def _parse_numeric_range(fact: CropKnowledgeFactModel) -> Optional[Dict[str, Optional[float]]]:
    sv = fact.structured_value_json if isinstance(fact.structured_value_json, dict) else None
    if sv and any(k in sv for k in ("min", "max", "optimal_min", "optimal_max", "min_mm", "max_mm", "max_ec_ds_m")):
        return {
            "min": sv.get("min", sv.get("min_mm")),
            "max": sv.get("max", sv.get("max_mm", sv.get("max_ec_ds_m"))),
            "optimal_min": sv.get("optimal_min", sv.get("optimal_min_mm")),
            "optimal_max": sv.get("optimal_max", sv.get("optimal_max_mm", sv.get("optimal_max_ec_ds_m"))),
            "marginal_min": sv.get("marginal_min"),
            "marginal_max": sv.get("marginal_max"),
        }
    raw = (fact.value_normalized or fact.value_raw or "").strip()
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[-–to]+\s*(-?\d+(?:\.\d+)?)\s*$", raw, re.IGNORECASE)
    if m:
        return {
            "min": float(m.group(1)),
            "max": float(m.group(2)),
            "optimal_min": None,
            "optimal_max": None,
            "marginal_min": None,
            "marginal_max": None,
        }
    m_max = re.match(r"^\s*(?:<=|max\s*[:=]?\s*)(-?\d+(?:\.\d+)?)\s*$", raw, re.IGNORECASE)
    if m_max:
        return {
            "min": None,
            "max": float(m_max.group(1)),
            "optimal_min": None,
            "optimal_max": None,
            "marginal_min": None,
            "marginal_max": None,
        }
    m_min = re.match(r"^\s*(?:>=|min\s*[:=]?\s*)(-?\d+(?:\.\d+)?)\s*$", raw, re.IGNORECASE)
    if m_min:
        return {
            "min": float(m_min.group(1)),
            "max": None,
            "optimal_min": None,
            "optimal_max": None,
            "marginal_min": None,
            "marginal_max": None,
        }
    return None


def _parse_string_list(fact: CropKnowledgeFactModel) -> Optional[List[str]]:
    sv = fact.structured_value_json if isinstance(fact.structured_value_json, dict) else None
    if sv:
        for key in ("allowed", "preferred", "accepted", "allowed_values"):
            if isinstance(sv.get(key), list):
                return [str(x).strip() for x in sv[key] if str(x).strip()]
    raw = (fact.value_normalized or fact.value_raw or "").strip()
    if raw.startswith("["):
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, list):
                return [str(x).strip() for x in loaded if str(x).strip()]
        except Exception:
            pass
    if "," in raw:
        return [x.strip() for x in raw.split(",") if x.strip()]
    return [raw] if raw else None


def _fact_matches_subarea(
    fact: Any,
    sub: _SubAreaSpec,
    district: Optional[str],
    taluka: Optional[str],
) -> bool:
    scope = getattr(fact, "geographic_scope", None) or (
        "agro_climatic_zone" if getattr(fact, "agro_climatic_zone_code", None) else "state"
    )
    z_code = getattr(fact, "agro_climatic_zone_code", None)
    f_dist = getattr(fact, "district_name", None)
    f_tal = getattr(fact, "taluka_name", None)
    f_smu = getattr(fact, "soil_mapping_unit_code", None)

    if scope == "state":
        return True
    if scope == "soil_mapping_unit":
        return bool(f_smu and sub.smu_code and f_smu.strip().lower() == sub.smu_code.strip().lower())
    if scope == "taluka":
        if not taluka or not f_tal:
            return False
        if f_tal.strip().lower() != taluka.strip().lower():
            return False
        if f_dist and district and f_dist.strip().lower() != district.strip().lower():
            return False
        return True
    if scope == "district":
        return bool(district and f_dist and f_dist.strip().lower() == district.strip().lower())
    if scope == "agro_climatic_zone":
        if z_code:
            return bool(sub.zone_code and z_code.strip().upper() == sub.zone_code.strip().upper())
        if f_dist and district:
            return f_dist.strip().lower() == district.strip().lower()
        return False
    return False


def _geo_specificity_rank(geo_scope: Optional[str]) -> int:
    mapping = {
        "soil_mapping_unit": 0,
        "taluka": 0,
        "district": 1,
        "agro_climatic_zone": 2,
        "state": 3,
    }
    return mapping.get(geo_scope or "state", 4)


def _eval_numeric(
    *,
    criterion_key: str,
    sub_parameter: str,
    observed: Optional[float],
    observed_unit: Optional[str],
    observed_origin: ObservationOrigin,
    fact: CropKnowledgeFactModel,
    geo_label: str,
    missing_farmer_key: Optional[str] = None,
    allow_hard_on_mapped: bool = True,
) -> CriterionEvaluation:
    threshold_unit = fact.unit_normalized or fact.unit_raw
    rng = _parse_numeric_range(fact)
    effective_hard = bool(fact.is_hard_constraint and fact.evidence_tier == "tier_1")

    if observed is None:
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=CriterionStatus.UNKNOWN,
            observed_value=None,
            observed_unit=observed_unit,
            observed_origin=ObservationOrigin.UNKNOWN,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            threshold_unit=threshold_unit,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=effective_hard,
            geographic_applicability=geo_label,
            explanation=(
                f"Observation for '{sub_parameter}' is missing; cannot verify against approved range "
                f"({fact.value_normalized or fact.value_raw} {threshold_unit or ''}).".strip()
            ),
            mitigation=f"Provide or measure {sub_parameter} ({missing_farmer_key})." if missing_farmer_key else None,
        )

    if not _units_compatible(observed_unit, threshold_unit):
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=CriterionStatus.UNKNOWN,
            observed_value=observed,
            observed_unit=observed_unit,
            observed_origin=observed_origin,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            threshold_unit=threshold_unit,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=False,
            geographic_applicability=geo_label,
            explanation=(
                f"Unit mismatch for '{sub_parameter}': observed in '{observed_unit}', approved threshold in '{threshold_unit}'. "
                "Comparison withheld rather than forcing invalid unit conversion."
            ),
        )

    if not rng:
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=CriterionStatus.UNKNOWN,
            observed_value=observed,
            observed_unit=observed_unit,
            observed_origin=observed_origin,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            threshold_unit=threshold_unit,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=effective_hard,
            geographic_applicability=geo_label,
            explanation=f"Threshold '{fact.value_raw}' is non-numeric; cannot apply automated range check.",
        )

    lo = rng.get("min")
    hi = rng.get("max")
    opt_lo = rng.get("optimal_min")
    opt_hi = rng.get("optimal_max")
    marg_lo = rng.get("marginal_min")
    marg_hi = rng.get("marginal_max")

    in_tolerable = (lo is None or observed >= lo) and (hi is None or observed <= hi)
    in_optimal = (
        (opt_lo is not None or opt_hi is not None)
        and (opt_lo is None or observed >= opt_lo)
        and (opt_hi is None or observed <= opt_hi)
    )
    in_marginal = (
        (marg_lo is not None or marg_hi is not None)
        and (marg_lo is None or observed >= marg_lo)
        and (marg_hi is None or observed <= marg_hi)
    )

    is_mapped_pred = observed_origin == ObservationOrigin.MAPPED_OBSERVATION
    pred_caveat = " (mapped 250m prediction — confirmatory laboratory/SHC test recommended)" if is_mapped_pred else ""

    if in_tolerable:
        if in_optimal and not is_mapped_pred:
            status = CriterionStatus.OPTIMAL
            expl = f"{sub_parameter} ({observed} {observed_unit or ''}) lies within the optimal band ({opt_lo}–{opt_hi}).".strip()
        elif in_optimal and is_mapped_pred:
            status = CriterionStatus.ACCEPTABLE
            expl = f"{sub_parameter} ({observed} {observed_unit or ''}) lies within optimal limits{pred_caveat}.".strip()
        else:
            status = CriterionStatus.ACCEPTABLE
            expl = f"{sub_parameter} ({observed} {observed_unit or ''}) satisfies approved limits ({fact.value_normalized or fact.value_raw}){pred_caveat}.".strip()
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=status,
            observed_value=observed,
            observed_unit=observed_unit,
            observed_origin=observed_origin,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            threshold_unit=threshold_unit,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=effective_hard,
            geographic_applicability=geo_label,
            explanation=expl,
        )

    if in_marginal:
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=CriterionStatus.MARGINAL,
            observed_value=observed,
            observed_unit=observed_unit,
            observed_origin=observed_origin,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            threshold_unit=threshold_unit,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=effective_hard,
            geographic_applicability=geo_label,
            explanation=f"{sub_parameter} ({observed} {observed_unit or ''}) is outside primary band but inside marginal tolerance{pred_caveat}.".strip(),
            mitigation=f"Manage {sub_parameter} toward approved target range ({fact.value_normalized or fact.value_raw}).",
        )

    # Outside range: check whether Tier 1 hard exclusion is authorized
    if effective_hard and (allow_hard_on_mapped or not is_mapped_pred):
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=CriterionStatus.VIOLATED,
            observed_value=observed,
            observed_unit=observed_unit,
            observed_origin=observed_origin,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            threshold_unit=threshold_unit,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=True,
            geographic_applicability=geo_label,
            explanation=(
                f"Tier 1 hard constraint violated for {sub_parameter}: observed {observed} {observed_unit or ''} "
                f"falls outside {fact.value_normalized or fact.value_raw}."
            ).strip(),
        )

    return CriterionEvaluation(
        criterion_key=criterion_key,
        sub_parameter=sub_parameter,
        status=CriterionStatus.MARGINAL,
        observed_value=observed,
        observed_unit=observed_unit,
        observed_origin=observed_origin,
        threshold_or_range=fact.value_normalized or fact.value_raw,
        threshold_unit=threshold_unit,
        source_id=fact.source_id,
        page_or_table_ref=fact.page_or_table_ref,
        evidence_tier=fact.evidence_tier,
        is_hard_constraint=False,
        geographic_applicability=geo_label,
        explanation=(
            f"{sub_parameter} ({observed} {observed_unit or ''}) falls outside {fact.value_normalized or fact.value_raw}"
            f"{pred_caveat}; flagged marginal rather than Tier 1 hard exclusion."
        ),
        mitigation=(
            f"Confirm {sub_parameter} with laboratory testing and apply soil/water amendments if verified outside limits."
            if is_mapped_pred
            else f"Address {sub_parameter} deviation ({fact.value_normalized or fact.value_raw})."
        ),
    )


def _derive_season_context(
    db: Session,
    analysis_input: TypedAnalysisInput,
    approved_facts: List[CropKnowledgeFactModel],
) -> SeasonContextSummary:
    manual = _normalize_season_code(analysis_input.manual_season_code)
    if manual:
        return SeasonContextSummary(
            selected_season=manual,
            derived_season=None,
            effective_season=manual,
            derivation_status="manual_selected",
            calendar_source=None,
            note=f"Season '{manual}' selected manually by farmer/caller.",
        )

    # Attempt derivation strictly from approved local cropping calendar facts (never hardcoded dates)
    zone_codes = {z.zone_code for z in analysis_input.agro_climatic_zone_intersections}
    district = analysis_input.administrative_context.district
    taluka = analysis_input.administrative_context.taluka
    adate = analysis_input.analysis_date
    md = (adate.month, adate.day)

    calendar_facts = [
        f
        for f in approved_facts
        if f.dimension == "season_sowing"
        and f.parameter_key == "local_cropping_calendar"
        and f.evidence_tier in ("tier_1", "tier_2")
    ]
    for cf in calendar_facts:
        geo_ok = cf.geographic_scope == "state" or (
            (cf.agro_climatic_zone_code and cf.agro_climatic_zone_code in zone_codes)
            or (cf.district_name and district and cf.district_name.lower() == district.lower())
            or (cf.taluka_name and taluka and cf.taluka_name.lower() == taluka.lower())
        )
        if not geo_ok:
            continue
        sv = cf.structured_value_json if isinstance(cf.structured_value_json, dict) else {}
        s_m = sv.get("start_month")
        s_d = sv.get("start_day", 1)
        e_m = sv.get("end_month")
        e_d = sv.get("end_day", 28)
        derived_s = _normalize_season_code(cf.season_code or sv.get("season_code"))
        if s_m and e_m and derived_s:
            start_md = (int(s_m), int(s_d))
            end_md = (int(e_m), int(e_d))
            in_win = (start_md <= md <= end_md) if start_md <= end_md else (md >= start_md or md <= end_md)
            if in_win:
                return SeasonContextSummary(
                    selected_season=None,
                    derived_season=derived_s,
                    effective_season=derived_s,
                    derivation_status="calendar_derived",
                    calendar_source=cf.source_id,
                    note=(
                        f"Season '{derived_s}' derived from verified local calendar source "
                        f"'{cf.source_id or 'approved_calendar'}' for analysis date {adate.isoformat()}."
                    ),
                )

    return SeasonContextSummary(
        selected_season=None,
        derived_season=None,
        effective_season=None,
        derivation_status="unavailable",
        calendar_source=None,
        note=(
            "Automatic season detection is unavailable because no verified location-specific cropping "
            "calendar record covers this farm and analysis date; select season manually."
        ),
    )


def _build_subareas(analysis_input: TypedAnalysisInput) -> List[_SubAreaSpec]:
    smus = analysis_input.soil_mapping_units
    default_smu = smus[0] if len(smus) == 1 else None
    zones = analysis_input.agro_climatic_zone_intersections

    if not zones:
        area_ha = (
            analysis_input.calculated_area_hectares
            if analysis_input.calculated_area_hectares is not None
            else (analysis_input.declared_area_hectares or 0.0)
        )
        return [
            _SubAreaSpec(
                zone_code=None,
                zone_name=None,
                smu_code=default_smu.unit_code if default_smu else None,
                area_hectares=float(area_ha),
                area_percent=100.0,
                smu_texture=default_smu.texture_class if default_smu else None,
                smu_depth=default_smu.depth_class if default_smu else None,
                smu_drainage=default_smu.drainage_class if default_smu else None,
                is_unmapped_area=False,
            )
        ]

    subareas: List[_SubAreaSpec] = []
    pct_sum = 0.0
    total_ha = analysis_input.calculated_area_hectares or sum(z.area_hectares for z in zones) or 0.0

    for idx, z in enumerate(zones):
        pct = z.percentage_of_farm_mapped_area
        if pct is None:
            pct = round((z.area_hectares / total_ha) * 100.0, 2) if total_ha > 0 else round(100.0 / len(zones), 2)
        pct_sum += float(pct)

        matching_smu = None
        if z.soil_mapping_unit_code:
            matching_smu = next((s for s in smus if s.unit_code == z.soil_mapping_unit_code), None)
        if matching_smu is None and idx < len(smus) and len(smus) == len(zones):
            matching_smu = smus[idx]
        if matching_smu is None:
            matching_smu = default_smu

        subareas.append(
            _SubAreaSpec(
                zone_code=z.zone_code,
                zone_name=z.zone_name or z.zone_label,
                smu_code=z.soil_mapping_unit_code or (matching_smu.unit_code if matching_smu else None),
                area_hectares=float(z.area_hectares),
                area_percent=float(pct),
                smu_texture=z.smu_texture_class or (matching_smu.texture_class if matching_smu else None),
                smu_depth=z.smu_depth_class or (matching_smu.depth_class if matching_smu else None),
                smu_drainage=z.smu_drainage_class or (matching_smu.drainage_class if matching_smu else None),
                is_unmapped_area=False,
            )
        )

    # Account for partial polygon coverage if unmapped fraction exceeds negligible sliver (0.5%)
    if total_ha > 0 and pct_sum < 99.5 and (analysis_input.geometry_type or "").lower() in ("polygon", "multipolygon"):
        rem_pct = round(100.0 - pct_sum, 2)
        rem_ha = round(max(total_ha - sum(s.area_hectares for s in subareas), 0.0), 4)
        if rem_pct > 0.5:
            subareas.append(
                _SubAreaSpec(
                    zone_code=None,
                    zone_name="Unmapped polygon portion",
                    smu_code=None,
                    area_hectares=rem_ha,
                    area_percent=rem_pct,
                    is_unmapped_area=True,
                )
            )
    return subareas


def _get_soil_observation(
    sub: _SubAreaSpec,
    analysis_input: TypedAnalysisInput,
    param_key: str,
) -> Tuple[Any, Optional[str], ObservationOrigin]:
    lab = analysis_input.soil_observations.laboratory
    farmer = analysis_input.soil_observations.farmer_reported
    mapped = analysis_input.soil_observations.mapped

    pk = param_key.lower()
    if pk in ("soil_ph", "ph", "ph_tolerable_range", "ph_range"):
        if lab and lab.soil_ph is not None:
            return lab.soil_ph, "pH", ObservationOrigin.LABORATORY_MEASURED
        if mapped and mapped.soil_ph is not None:
            return mapped.soil_ph, "pH", ObservationOrigin.MAPPED_OBSERVATION
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("electrical_conductivity_ds_m", "soil_ec_ds_m", "ec_ds_m", "salinity_ec"):
        if lab and lab.electrical_conductivity_ds_m is not None:
            return lab.electrical_conductivity_ds_m, "dS/m", ObservationOrigin.LABORATORY_MEASURED
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("soil_organic_carbon_pct", "organic_carbon_pct", "soc_pct"):
        if lab and lab.organic_carbon_pct is not None:
            return lab.organic_carbon_pct, "%", ObservationOrigin.LABORATORY_MEASURED
        if mapped and mapped.soc_pct is not None:
            return mapped.soc_pct, "%", ObservationOrigin.MAPPED_OBSERVATION
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("soil_texture", "preferred_textures", "texture"):
        if lab and lab.soil_texture:
            return lab.soil_texture, None, ObservationOrigin.LABORATORY_MEASURED
        if farmer and farmer.soil_texture:
            return farmer.soil_texture, None, ObservationOrigin.FARMER_REPORTED
        if sub.smu_texture:
            return sub.smu_texture, None, ObservationOrigin.MAPPED_OBSERVATION
        if mapped and mapped.texture_class:
            return mapped.texture_class, None, ObservationOrigin.MAPPED_OBSERVATION
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("soil_depth_cm", "effective_soil_depth_cm", "depth_cm"):
        if lab and lab.soil_depth_cm is not None:
            return lab.soil_depth_cm, "cm", ObservationOrigin.LABORATORY_MEASURED
        if farmer and farmer.soil_depth_cm is not None:
            return farmer.soil_depth_cm, "cm", ObservationOrigin.FARMER_REPORTED
        if sub.smu_depth:
            return sub.smu_depth, None, ObservationOrigin.MAPPED_OBSERVATION
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("drainage", "soil_drainage"):
        if lab and lab.drainage:
            return lab.drainage, None, ObservationOrigin.LABORATORY_MEASURED
        if farmer and farmer.drainage:
            return farmer.drainage, None, ObservationOrigin.FARMER_REPORTED
        if sub.smu_drainage:
            return sub.smu_drainage, None, ObservationOrigin.MAPPED_OBSERVATION
        if mapped and mapped.drainage_class:
            return mapped.drainage_class, None, ObservationOrigin.MAPPED_OBSERVATION
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("available_nitrogen_kg_ha",):
        if lab and lab.available_nitrogen_kg_ha is not None:
            return lab.available_nitrogen_kg_ha, "kg/ha", ObservationOrigin.LABORATORY_MEASURED
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("available_phosphorus_kg_ha",):
        if lab and lab.available_phosphorus_kg_ha is not None:
            return lab.available_phosphorus_kg_ha, "kg/ha", ObservationOrigin.LABORATORY_MEASURED
        return None, None, ObservationOrigin.UNKNOWN

    if pk in ("available_potassium_kg_ha",):
        if lab and lab.available_potassium_kg_ha is not None:
            return lab.available_potassium_kg_ha, "kg/ha", ObservationOrigin.LABORATORY_MEASURED
        return None, None, ObservationOrigin.UNKNOWN

    return None, None, ObservationOrigin.UNKNOWN


def _eval_text_match(
    *,
    criterion_key: str,
    sub_parameter: str,
    observed: Optional[str],
    observed_origin: ObservationOrigin,
    fact: CropKnowledgeFactModel,
    geo_label: str,
    missing_farmer_key: Optional[str] = None,
) -> CriterionEvaluation:
    effective_hard = bool(fact.is_hard_constraint and fact.evidence_tier == "tier_1")
    allowed = _parse_string_list(fact) or []
    sv = fact.structured_value_json if isinstance(fact.structured_value_json, dict) else {}
    excluded = [str(x).strip() for x in sv.get("excluded", [])] if isinstance(sv.get("excluded"), list) else []

    if not observed:
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=CriterionStatus.UNKNOWN,
            observed_value=None,
            observed_origin=ObservationOrigin.UNKNOWN,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=effective_hard,
            geographic_applicability=geo_label,
            explanation=f"Observed '{sub_parameter}' is missing; cannot verify against approved '{fact.value_raw}'.",
            mitigation=f"Provide observed {sub_parameter} ({missing_farmer_key})." if missing_farmer_key else None,
        )

    obs_norm = observed.strip().lower()
    if any(ex.lower() in obs_norm or obs_norm in ex.lower() for ex in excluded):
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=CriterionStatus.VIOLATED if effective_hard else CriterionStatus.MARGINAL,
            observed_value=observed,
            observed_origin=observed_origin,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=effective_hard,
            geographic_applicability=geo_label,
            explanation=f"Observed {sub_parameter} '{observed}' matches excluded condition ({', '.join(excluded)}).",
            mitigation=None if effective_hard else f"Mitigate {sub_parameter} limitation.",
        )

    if any(al.lower() in obs_norm or obs_norm in al.lower() for al in allowed):
        status = CriterionStatus.OPTIMAL if sv.get("optimal_match") else CriterionStatus.ACCEPTABLE
        return CriterionEvaluation(
            criterion_key=criterion_key,
            sub_parameter=sub_parameter,
            status=status,
            observed_value=observed,
            observed_origin=observed_origin,
            threshold_or_range=fact.value_normalized or fact.value_raw,
            source_id=fact.source_id,
            page_or_table_ref=fact.page_or_table_ref,
            evidence_tier=fact.evidence_tier,
            is_hard_constraint=effective_hard,
            geographic_applicability=geo_label,
            explanation=f"Observed {sub_parameter} '{observed}' matches approved requirement ({', '.join(allowed)}).",
        )

    return CriterionEvaluation(
        criterion_key=criterion_key,
        sub_parameter=sub_parameter,
        status=CriterionStatus.VIOLATED if effective_hard else CriterionStatus.MARGINAL,
        observed_value=observed,
        observed_origin=observed_origin,
        threshold_or_range=fact.value_normalized or fact.value_raw,
        source_id=fact.source_id,
        page_or_table_ref=fact.page_or_table_ref,
        evidence_tier=fact.evidence_tier,
        is_hard_constraint=effective_hard,
        geographic_applicability=geo_label,
        explanation=f"Observed {sub_parameter} '{observed}' does not match approved list ({', '.join(allowed)}).",
        mitigation=None if effective_hard else f"Verify field suitability for {sub_parameter}='{observed}'.",
    )


def _evaluate_subarea_for_crop(
    *,
    crop_code: str,
    cycle_type: str,
    sub: _SubAreaSpec,
    analysis_input: TypedAnalysisInput,
    season_ctx: SeasonContextSummary,
    all_crop_facts: List[CropKnowledgeFactModel],
    all_crop_cycles: List[CropKnowledgeCycleModel],
    all_crop_rotations: List[CropRotationIntercroppingModel],
    unresolved_conflicts: List[CropKnowledgeConflictModel],
) -> Dict[str, Any]:
    district = analysis_input.administrative_context.district
    taluka = analysis_input.administrative_context.taluka
    geo_label = sub.zone_code or district or "Maharashtra"

    if sub.is_unmapped_area:
        return {
            "zone_eval": ZoneSubfieldEvaluation(
                zone_code=None,
                zone_name=sub.zone_name,
                area_hectares=sub.area_hectares,
                area_percent=sub.area_percent,
                suitability_state=SuitabilityState.INSUFFICIENT_EVIDENCE,
                criteria=[],
                unresolved_reasons=["Unmapped polygon portion lacks verified agro-climatic zone vector coverage."],
            ),
            "criteria": [],
            "missing_farmer_keys": set(),
            "missing_institutional": ["spatial_agro_climatic_zone_coverage"],
            "approved_tier12_dims": set(),
            "tiers_used": set(),
            "geo_scopes_used": set(),
            "facts_used": [],
            "has_unresolved_conflict": False,
        }

    # 1. Geographic applicability filter (strict non-extrapolation)
    applicable_facts = [f for f in all_crop_facts if _fact_matches_subarea(f, sub, district, taluka)]
    applicable_cycles = [c for c in all_crop_cycles if _fact_matches_subarea(c, sub, district, taluka)]
    applicable_rotations = [r for r in all_crop_rotations if _fact_matches_subarea(r, sub, district, taluka)]

    has_any_crop_geo_restriction = any(
        (f.geographic_scope != "state") for f in all_crop_facts
    ) or any((c.agro_climatic_zone_code or c.district_name) for c in all_crop_cycles)

    criteria: List[CriterionEvaluation] = []
    missing_farmer_keys: set[str] = set()
    missing_institutional: List[str] = []
    approved_tier12_dims: set[str] = set()
    tiers_used: set[str] = set()
    geo_scopes_used: set[str] = set()
    hard_violations: List[str] = []
    marginal_reasons: List[str] = []
    unresolved_reasons: List[str] = []

    conflict_params = {(c.dimension, c.parameter_key) for c in unresolved_conflicts}
    has_active_conflict = bool(unresolved_conflicts)

    def _record_fact_used(f: Any) -> None:
        tiers_used.add(f.evidence_tier)
        geo_scopes_used.add(getattr(f, "geographic_scope", "agro_climatic_zone"))
        if f.evidence_tier in ("tier_1", "tier_2") and (getattr(f, "dimension", None), getattr(f, "parameter_key", None)) not in conflict_params:
            dim = getattr(f, "dimension", "season_sowing")
            if dim == "duration":
                approved_tier12_dims.add("season_sowing")
            elif dim == "heat_threshold":
                approved_tier12_dims.add("climate")
            else:
                approved_tier12_dims.add(dim)

    # ------------------------------------------------------------------
    # Criterion 1: Agro-climatic Zone & Geographic Applicability
    # ------------------------------------------------------------------
    reg_facts = [f for f in applicable_facts if f.dimension == "regional_suitability"]
    if sub.zone_code is None and (
        "agro_climatic_zone" in analysis_input.administrative_context.missing_spatial_dimensions
    ):
        missing_dims = analysis_input.administrative_context.missing_spatial_dimensions
        if reg_facts or not has_any_crop_geo_restriction:
            # Even if crop has state facts, spatial coverage absence is disclosed honestly
            pass
        if has_any_crop_geo_restriction and not applicable_facts:
            missing_institutional.append("applicable_geographic_evidence")
            unresolved_reasons.append(
                f"Missing verified spatial coverage ({', '.join(missing_dims)}); crop requires regional applicability evidence."
            )
            criteria.append(
                CriterionEvaluation(
                    criterion_key="agro_climatic_zone",
                    sub_parameter="geographic_applicability",
                    status=CriterionStatus.UNKNOWN,
                    observed_value=None,
                    observed_origin=ObservationOrigin.UNKNOWN,
                    geographic_applicability="unverified",
                    explanation=(
                        f"Missing spatial coverage ({', '.join(missing_dims)}); cannot confirm regional agronomic applicability without inventing zone."
                    ),
                )
            )
        else:
            criteria.append(
                CriterionEvaluation(
                    criterion_key="agro_climatic_zone",
                    sub_parameter="geographic_applicability",
                    status=CriterionStatus.MARGINAL if has_any_crop_geo_restriction else CriterionStatus.UNKNOWN,
                    observed_value=district or "unmapped_point",
                    observed_origin=ObservationOrigin.UNKNOWN,
                    geographic_applicability=geo_label,
                    explanation=(
                        f"Spatial boundary/zone dataset unavailable ({', '.join(missing_dims)}); only statewide facts apply."
                    ),
                )
            )
    else:
        if reg_facts:
            for rf in reg_facts:
                _record_fact_used(rf)
                sv = rf.structured_value_json if isinstance(rf.structured_value_json, dict) else {}
                val_low = (rf.value_normalized or rf.value_raw or "").lower()
                is_excluded = bool(sv.get("excluded") is True or "unsuitable" in val_low or "excluded" in val_low)
                is_hard = bool(rf.is_hard_constraint and rf.evidence_tier == "tier_1")
                if is_excluded:
                    st = CriterionStatus.VIOLATED if is_hard else CriterionStatus.MARGINAL
                    expl = f"Zone/region '{geo_label}' is marked '{rf.value_raw}' by {rf.source_id}."
                    if st == CriterionStatus.VIOLATED:
                        hard_violations.append(expl)
                    else:
                        marginal_reasons.append(expl)
                else:
                    st = CriterionStatus.OPTIMAL if "optimal" in val_low or sv.get("optimal") else CriterionStatus.ACCEPTABLE
                    expl = f"Approved regional evidence ({rf.source_id}) supports cultivation in '{geo_label}'."
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="agro_climatic_zone",
                        sub_parameter="regional_suitability",
                        status=st,
                        observed_value=sub.zone_code or district,
                        observed_origin=ObservationOrigin.DERIVED_SPATIAL,
                        threshold_or_range=rf.value_raw,
                        source_id=rf.source_id,
                        page_or_table_ref=rf.page_or_table_ref,
                        evidence_tier=rf.evidence_tier,
                        is_hard_constraint=is_hard,
                        geographic_applicability=geo_label,
                        explanation=expl,
                    )
                )
        elif has_any_crop_geo_restriction and not applicable_facts:
            missing_institutional.append("zone_specific_agronomic_evidence")
            unresolved_reasons.append(
                f"No approved crop facts cover '{geo_label}' (existing crop facts apply to other zones/districts and are not extrapolated)."
            )
            criteria.append(
                CriterionEvaluation(
                    criterion_key="agro_climatic_zone",
                    sub_parameter="geographic_applicability",
                    status=CriterionStatus.UNKNOWN,
                    observed_value=sub.zone_code or district,
                    observed_origin=ObservationOrigin.DERIVED_SPATIAL,
                    geographic_applicability=geo_label,
                    explanation=f"No approved evidence applies to '{geo_label}'; cross-zone extrapolation is prohibited.",
                )
            )
        else:
            criteria.append(
                CriterionEvaluation(
                    criterion_key="agro_climatic_zone",
                    sub_parameter="geographic_applicability",
                    status=CriterionStatus.ACCEPTABLE if applicable_facts else CriterionStatus.UNKNOWN,
                    observed_value=sub.zone_code or district,
                    observed_origin=ObservationOrigin.DERIVED_SPATIAL if sub.zone_code else ObservationOrigin.UNKNOWN,
                    geographic_applicability=geo_label,
                    explanation=(
                        f"Applicable approved evidence exists for '{geo_label}'."
                        if applicable_facts
                        else f"No approved regional suitability evidence found for '{geo_label}'."
                    ),
                )
            )

    # ------------------------------------------------------------------
    # Criterion 2: Season & Sowing-Window / Perennial Cycle Compatibility
    # ------------------------------------------------------------------
    season_facts = [f for f in applicable_facts if f.dimension in ("season_sowing", "duration") and f.parameter_key != "local_cropping_calendar"]
    if cycle_type == "perennial_horticultural":
        per_cycles = [c for c in applicable_cycles if c.cycle_type == "perennial_horticultural"]
        target_bahar = _normalize_season_code(analysis_input.cropping_history.target_bahar)
        if per_cycles:
            for pc in per_cycles:
                tiers_used.add(pc.evidence_tier)
                geo_scopes_used.add("agro_climatic_zone" if pc.agro_climatic_zone_code else "state")
                if pc.evidence_tier in ("tier_1", "tier_2"):
                    approved_tier12_dims.add("season_sowing")
            matched_cycle = None
            if target_bahar:
                matched_cycle = next((c for c in per_cycles if c.cycle_code == target_bahar), None)
            else:
                matched_cycle = next((c for c in per_cycles if c.cycle_code == "perennial_continuous"), None)
            if matched_cycle:
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="season_sowing",
                        sub_parameter="perennial_bahar_cycle",
                        status=CriterionStatus.OPTIMAL,
                        observed_value=matched_cycle.cycle_code,
                        observed_origin=ObservationOrigin.FARMER_REPORTED if target_bahar else ObservationOrigin.UNKNOWN,
                        threshold_or_range=", ".join(c.cycle_code for c in per_cycles),
                        source_id=matched_cycle.source_id,
                        page_or_table_ref=matched_cycle.page_or_table_ref,
                        evidence_tier=matched_cycle.evidence_tier,
                        geographic_applicability=matched_cycle.agro_climatic_zone_code or geo_label,
                        explanation=f"Perennial horticultural crop evaluated on approved cycle '{matched_cycle.cycle_label}' (kept separate from annual Kharif/Rabi rules).",
                    )
                )
            elif target_bahar:
                marginal_reasons.append(f"Selected Bahar '{target_bahar}' lacks approved cycle evidence for '{crop_code}'.")
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="season_sowing",
                        sub_parameter="perennial_bahar_cycle",
                        status=CriterionStatus.MARGINAL,
                        observed_value=target_bahar,
                        observed_origin=ObservationOrigin.FARMER_REPORTED,
                        threshold_or_range=", ".join(c.cycle_code for c in per_cycles),
                        evidence_tier=per_cycles[0].evidence_tier,
                        source_id=per_cycles[0].source_id,
                        geographic_applicability=geo_label,
                        explanation=f"Requested Bahar '{target_bahar}' is not among approved cycles ({', '.join(c.cycle_code for c in per_cycles)}).",
                        mitigation="Select an approved Bahar cycle for this region.",
                    )
                )
            else:
                missing_farmer_keys.add("target_bahar")
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="season_sowing",
                        sub_parameter="perennial_bahar_cycle",
                        status=CriterionStatus.UNKNOWN,
                        observed_value=None,
                        threshold_or_range=", ".join(c.cycle_code for c in per_cycles),
                        evidence_tier=per_cycles[0].evidence_tier,
                        source_id=per_cycles[0].source_id,
                        geographic_applicability=geo_label,
                        explanation="Specify target Bahar (Mrig, Hasta, Ambia) to confirm orchard water/pruning cycle.",
                    )
                )
        elif season_facts:
            for sf in season_facts:
                _record_fact_used(sf)
            criteria.append(
                CriterionEvaluation(
                    criterion_key="season_sowing",
                    sub_parameter="perennial_cycle",
                    status=CriterionStatus.ACCEPTABLE,
                    observed_value=target_bahar or "perennial",
                    source_id=season_facts[0].source_id,
                    evidence_tier=season_facts[0].evidence_tier,
                    geographic_applicability=geo_label,
                    explanation="Approved perennial horticultural timing fact applies.",
                )
            )
        else:
            missing_institutional.append("approved_perennial_cycle_evidence")
            criteria.append(
                CriterionEvaluation(
                    criterion_key="season_sowing",
                    sub_parameter="perennial_bahar_cycle",
                    status=CriterionStatus.UNKNOWN,
                    geographic_applicability=geo_label,
                    explanation="No approved perennial/Bahar cycle evidence exists for this crop.",
                )
            )
    else:
        ann_cycles = [c for c in applicable_cycles if c.cycle_type == "annual_seasonal"]
        eff_season = season_ctx.effective_season
        has_season_ev = bool(ann_cycles or season_facts)
        for ac in ann_cycles:
            tiers_used.add(ac.evidence_tier)
            geo_scopes_used.add("agro_climatic_zone" if ac.agro_climatic_zone_code else "state")
            if ac.evidence_tier in ("tier_1", "tier_2"):
                approved_tier12_dims.add("season_sowing")
        for sf in season_facts:
            _record_fact_used(sf)

        if not has_season_ev:
            missing_institutional.append("approved_season_calendar_evidence")
            criteria.append(
                CriterionEvaluation(
                    criterion_key="season_sowing",
                    sub_parameter="season_compatibility",
                    status=CriterionStatus.UNKNOWN,
                    observed_value=eff_season,
                    geographic_applicability=geo_label,
                    explanation="No approved season or sowing-window evidence exists for this crop in this geography.",
                )
            )
        elif not eff_season:
            missing_farmer_keys.add("manual_season_selection")
            allowed_seasons = sorted(
                {c.cycle_code for c in ann_cycles}
                | {_normalize_season_code(f.season_code) for f in season_facts if f.season_code}
            )
            criteria.append(
                CriterionEvaluation(
                    criterion_key="season_sowing",
                    sub_parameter="season_compatibility",
                    status=CriterionStatus.UNKNOWN,
                    observed_value=None,
                    threshold_or_range=", ".join(s for s in allowed_seasons if s),
                    source_id=(ann_cycles[0].source_id if ann_cycles else season_facts[0].source_id),
                    evidence_tier=(ann_cycles[0].evidence_tier if ann_cycles else season_facts[0].evidence_tier),
                    geographic_applicability=geo_label,
                    explanation=(
                        "Target season is unknown because automatic location calendar derivation is unavailable; "
                        "farmer season selection is required."
                    ),
                )
            )
        else:
            allowed_seasons: set[str] = set()
            sowing_window_matched = True
            primary_tier = "tier_2"
            primary_src = None
            hard_season_facts = [
                sf for sf in season_facts if sf.is_hard_constraint and sf.evidence_tier == "tier_1"
            ]
            for ac in ann_cycles:
                allowed_seasons.add(_normalize_season_code(ac.cycle_code) or ac.cycle_code)
                if ac.evidence_tier == "tier_1":
                    primary_tier = "tier_1"
                primary_src = primary_src or ac.source_id
            for sf in season_facts:
                if sf.season_code:
                    allowed_seasons.add(_normalize_season_code(sf.season_code) or sf.season_code)
                sv = sf.structured_value_json if isinstance(sf.structured_value_json, dict) else {}
                for sc_item in sv.get("allowed_seasons", []):
                    allowed_seasons.add(_normalize_season_code(str(sc_item)) or str(sc_item))
                if sf.evidence_tier == "tier_1":
                    primary_tier = "tier_1"
                primary_src = primary_src or sf.source_id

            if eff_season in allowed_seasons or "annual" in allowed_seasons or "whole_year" in allowed_seasons:
                # Optional structured sowing date window check if defined
                for sf in season_facts:
                    sv = sf.structured_value_json if isinstance(sf.structured_value_json, dict) else {}
                    if (
                        (_normalize_season_code(sf.season_code) == eff_season)
                        and sv.get("sowing_start_mmdd")
                        and sv.get("sowing_end_mmdd")
                    ):
                        sm, sd = map(int, str(sv["sowing_start_mmdd"]).split("-"))
                        em, ed = map(int, str(sv["sowing_end_mmdd"]).split("-"))
                        md = (analysis_input.analysis_date.month, analysis_input.analysis_date.day)
                        in_win = ((sm, sd) <= md <= (em, ed)) if (sm, sd) <= (em, ed) else (md >= (sm, sd) or md <= (em, ed))
                        if not in_win:
                            sowing_window_matched = False

                if sowing_window_matched:
                    criteria.append(
                        CriterionEvaluation(
                            criterion_key="season_sowing",
                            sub_parameter="season_compatibility",
                            status=CriterionStatus.OPTIMAL,
                            observed_value=eff_season,
                            observed_origin=ObservationOrigin.FARMER_REPORTED if season_ctx.selected_season else ObservationOrigin.DERIVED_SPATIAL,
                            threshold_or_range=", ".join(sorted(allowed_seasons)),
                            source_id=primary_src,
                            evidence_tier=primary_tier,
                            geographic_applicability=geo_label,
                            explanation=f"Season '{eff_season}' matches approved cropping calendar ({', '.join(sorted(allowed_seasons))}).",
                        )
                    )
                else:
                    marginal_reasons.append(f"Analysis date {analysis_input.analysis_date.isoformat()} falls outside ideal {eff_season} sowing window.")
                    criteria.append(
                        CriterionEvaluation(
                            criterion_key="season_sowing",
                            sub_parameter="sowing_window",
                            status=CriterionStatus.MARGINAL,
                            observed_value=analysis_input.analysis_date.isoformat(),
                            threshold_or_range=f"{eff_season} approved sowing window",
                            source_id=primary_src,
                            evidence_tier=primary_tier,
                            geographic_applicability=geo_label,
                            explanation=f"Analysis date {analysis_input.analysis_date.isoformat()} is outside the ideal {eff_season} sowing window.",
                            mitigation="Verify whether late-sown varieties or moisture conservation apply.",
                        )
                    )
            else:
                is_hard_season = bool(hard_season_facts and primary_tier == "tier_1")
                st = CriterionStatus.VIOLATED if is_hard_season else CriterionStatus.MARGINAL
                expl = f"Target season '{eff_season}' is incompatible with approved season(s): {', '.join(sorted(allowed_seasons))}."
                if st == CriterionStatus.VIOLATED:
                    hard_violations.append(expl)
                else:
                    marginal_reasons.append(expl)
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="season_sowing",
                        sub_parameter="season_compatibility",
                        status=st,
                        observed_value=eff_season,
                        threshold_or_range=", ".join(sorted(allowed_seasons)),
                        source_id=primary_src,
                        evidence_tier=primary_tier,
                        is_hard_constraint=is_hard_season,
                        geographic_applicability=geo_label,
                        explanation=expl,
                    )
                )

    # ------------------------------------------------------------------
    # Criterion 3: Soil Evaluation (Lab > Farmer > SMU / 250m Mapped)
    # ------------------------------------------------------------------
    soil_facts = [f for f in applicable_facts if f.dimension == "soil"]
    for sf in soil_facts:
        _record_fact_used(sf)
        pk = sf.parameter_key
        if ("soil", pk) in conflict_params:
            unresolved_reasons.append(f"Unresolved source conflict on soil parameter '{pk}'.")
            criteria.append(
                CriterionEvaluation(
                    criterion_key="soil",
                    sub_parameter=pk,
                    status=CriterionStatus.UNKNOWN,
                    source_id=sf.source_id,
                    evidence_tier=sf.evidence_tier,
                    geographic_applicability=geo_label,
                    explanation=f"Unresolved source conflict exists for soil parameter '{pk}'; requires authorized resolution.",
                )
            )
            continue

        obs_val, obs_unit, obs_origin = _get_soil_observation(sub, analysis_input, pk)
        if pk in ("preferred_textures", "soil_texture", "texture", "drainage", "soil_drainage"):
            missing_key = "soil_texture" if "texture" in pk else "soil_drainage"
            if obs_val is None:
                missing_farmer_keys.add(missing_key)
            crit = _eval_text_match(
                criterion_key="soil",
                sub_parameter=pk,
                observed=str(obs_val) if obs_val is not None else None,
                observed_origin=obs_origin,
                fact=sf,
                geo_label=geo_label,
                missing_farmer_key=missing_key,
            )
        else:
            # Numeric soil parameter (pH, depth, EC, OC, N, P, K)
            if isinstance(obs_val, str):
                # Depth class string from SMU -> cannot compare directly against cm without numeric measurement
                missing_farmer_keys.add("soil_depth_cm")
                crit = CriterionEvaluation(
                    criterion_key="soil",
                    sub_parameter=pk,
                    status=CriterionStatus.UNKNOWN,
                    observed_value=obs_val,
                    observed_origin=obs_origin,
                    threshold_or_range=sf.value_normalized or sf.value_raw,
                    threshold_unit=sf.unit_normalized or sf.unit_raw,
                    source_id=sf.source_id,
                    page_or_table_ref=sf.page_or_table_ref,
                    evidence_tier=sf.evidence_tier,
                    geographic_applicability=geo_label,
                    explanation=f"Mapped soil depth class '{obs_val}' requires quantitative depth measurement (cm) for strict threshold check.",
                )
            else:
                if obs_val is None and pk in ("soil_depth_cm", "effective_soil_depth_cm", "depth_cm"):
                    missing_farmer_keys.add("soil_depth_cm")
                crit = _eval_numeric(
                    criterion_key="soil",
                    sub_parameter=pk,
                    observed=obs_val,
                    observed_unit=obs_unit,
                    observed_origin=obs_origin,
                    fact=sf,
                    geo_label=geo_label,
                    missing_farmer_key="soil_depth_cm" if "depth" in pk else None,
                    allow_hard_on_mapped=False,  # SoilGrids 250m predictions never hard-exclude alone
                )
        if crit.status == CriterionStatus.VIOLATED:
            hard_violations.append(crit.explanation)
        elif crit.status == CriterionStatus.MARGINAL:
            marginal_reasons.append(crit.explanation)
        criteria.append(crit)

    # ------------------------------------------------------------------
    # Criterion 4: Climate & Rainfall Suitability
    # ------------------------------------------------------------------
    climate_facts = [f for f in applicable_facts if f.dimension in ("climate", "heat_threshold")]
    clim_ctx = analysis_input.climate_context
    for cf in climate_facts:
        _record_fact_used(cf)
        pk = cf.parameter_key
        if (cf.dimension, pk) in conflict_params:
            unresolved_reasons.append(f"Unresolved source conflict on climate parameter '{pk}'.")
            criteria.append(
                CriterionEvaluation(
                    criterion_key="climate",
                    sub_parameter=pk,
                    status=CriterionStatus.UNKNOWN,
                    source_id=cf.source_id,
                    evidence_tier=cf.evidence_tier,
                    geographic_applicability=geo_label,
                    explanation=f"Unresolved source conflict for climate parameter '{pk}'.",
                )
            )
            continue

        obs_val: Optional[float] = None
        obs_unit: Optional[str] = None
        obs_origin = clim_ctx.origin if clim_ctx.is_available else ObservationOrigin.UNKNOWN
        pkl = pk.lower()
        if "rain" in pkl:
            if "sowing" in pkl:
                obs_val, obs_unit = clim_ctx.sowing_window_rain_mm, "mm"
            elif "monsoon" in pkl:
                obs_val, obs_unit = clim_ctx.monsoon_rainfall_mm, "mm"
            else:
                obs_val, obs_unit = clim_ctx.annual_rainfall_mm, "mm"
        elif "max" in pkl or "heat" in pkl:
            obs_val, obs_unit = (clim_ctx.forecast_max_temp_c if clim_ctx.forecast_max_temp_c is not None else clim_ctx.max_temperature_c), "degC"
        elif "min" in pkl:
            obs_val, obs_unit = clim_ctx.min_temperature_c, "degC"
        elif "temp" in pkl:
            obs_val, obs_unit = clim_ctx.mean_temperature_c, "degC"

        crit = _eval_numeric(
            criterion_key="climate",
            sub_parameter=pk,
            observed=obs_val,
            observed_unit=obs_unit if obs_val is not None else None,
            observed_origin=obs_origin,
            fact=cf,
            geo_label=geo_label,
            allow_hard_on_mapped=True,
        )
        if crit.status == CriterionStatus.VIOLATED:
            hard_violations.append(crit.explanation)
        elif crit.status == CriterionStatus.MARGINAL:
            marginal_reasons.append(crit.explanation)
        criteria.append(crit)

    # ------------------------------------------------------------------
    # Criterion 5: Irrigation Availability & Water Quality (Unit-Safe)
    # ------------------------------------------------------------------
    water_facts = [f for f in applicable_facts if f.dimension == "water_irrigation"]
    ir = analysis_input.irrigation_water
    for wf in water_facts:
        _record_fact_used(wf)
        pk = wf.parameter_key
        pkl = pk.lower()
        if ("water_irrigation", pk) in conflict_params:
            unresolved_reasons.append(f"Unresolved source conflict on water parameter '{pk}'.")
            criteria.append(
                CriterionEvaluation(
                    criterion_key="water_irrigation",
                    sub_parameter=pk,
                    status=CriterionStatus.UNKNOWN,
                    source_id=wf.source_id,
                    evidence_tier=wf.evidence_tier,
                    geographic_applicability=geo_label,
                    explanation=f"Unresolved source conflict for water parameter '{pk}'.",
                )
            )
            continue

        if pkl in ("irrigation_required", "requires_irrigation", "irrigation_availability"):
            sv = wf.structured_value_json if isinstance(wf.structured_value_json, dict) else {}
            req_bool = sv.get("required")
            if req_bool is None:
                req_bool = "required" in (wf.value_raw or "").lower() or "irrigated" in (wf.value_raw or "").lower()
            is_hard = bool(wf.is_hard_constraint and wf.evidence_tier == "tier_1")
            if ir.irrigation_available is None:
                missing_farmer_keys.add("irrigation_available")
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="water_irrigation",
                        sub_parameter=pk,
                        status=CriterionStatus.UNKNOWN,
                        threshold_or_range=wf.value_raw,
                        source_id=wf.source_id,
                        evidence_tier=wf.evidence_tier,
                        is_hard_constraint=is_hard,
                        geographic_applicability=geo_label,
                        explanation="Irrigation availability is unknown; cannot verify crop irrigation requirement.",
                        mitigation="Specify whether irrigation water is available.",
                    )
                )
            elif bool(req_bool) and ir.irrigation_available is False:
                st = CriterionStatus.VIOLATED if is_hard else CriterionStatus.MARGINAL
                expl = f"Crop requires irrigation ({wf.value_raw}), but farm reports no irrigation available."
                if st == CriterionStatus.VIOLATED:
                    hard_violations.append(expl)
                else:
                    marginal_reasons.append(expl)
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="water_irrigation",
                        sub_parameter=pk,
                        status=st,
                        observed_value="rainfed / no irrigation",
                        observed_origin=ir.availability_origin,
                        threshold_or_range=wf.value_raw,
                        source_id=wf.source_id,
                        evidence_tier=wf.evidence_tier,
                        is_hard_constraint=is_hard,
                        geographic_applicability=geo_label,
                        explanation=expl,
                    )
                )
            else:
                # Check irrigation reliability if specified
                if ir.reliability and ir.reliability.lower() in ("intermittent", "unreliable") and bool(req_bool):
                    marginal_reasons.append(f"Irrigation source reliability is '{ir.reliability}'.")
                    criteria.append(
                        CriterionEvaluation(
                            criterion_key="water_irrigation",
                            sub_parameter="irrigation_reliability",
                            status=CriterionStatus.MARGINAL,
                            observed_value=ir.reliability,
                            observed_origin=ir.availability_origin,
                            threshold_or_range="reliable irrigation",
                            source_id=wf.source_id,
                            evidence_tier=wf.evidence_tier,
                            geographic_applicability=geo_label,
                            explanation=f"Irrigation is available but reliability is '{ir.reliability}'.",
                            mitigation="Ensure backup irrigation or micro-irrigation scheduling.",
                        )
                    )
                else:
                    if bool(req_bool) and not ir.reliability:
                        missing_farmer_keys.add("irrigation_reliability")
                    criteria.append(
                        CriterionEvaluation(
                            criterion_key="water_irrigation",
                            sub_parameter=pk,
                            status=CriterionStatus.OPTIMAL if ir.reliability == "reliable" else CriterionStatus.ACCEPTABLE,
                            observed_value=ir.irrigation_source_type or ("irrigated" if ir.irrigation_available else "rainfed"),
                            observed_origin=ir.availability_origin,
                            threshold_or_range=wf.value_raw,
                            source_id=wf.source_id,
                            evidence_tier=wf.evidence_tier,
                            is_hard_constraint=is_hard,
                            geographic_applicability=geo_label,
                            explanation="Irrigation availability satisfies approved requirement.",
                        )
                    )
            continue

        # Water quality parameters (units preserved!)
        w_val: Optional[float] = None
        w_unit: Optional[str] = None
        if pkl in ("water_ec_ds_m", "irrigation_water_ec_ds_m", "ec_ds_m"):
            w_val, w_unit = ir.water_ec_ds_m, "dS/m"
        elif pkl in ("water_boron_mg_l", "boron_mg_l", "boron"):
            w_val, w_unit = ir.water_boron_mg_l, "mg/L"
        elif pkl in ("water_sar", "sar"):
            w_val, w_unit = ir.water_sar, "unitless"
        elif pkl in ("water_rsc_meq_l", "rsc_meq_l", "rsc"):
            w_val, w_unit = ir.water_rsc_meq_l, "meq/L"
        elif pkl in ("water_ph", "ph"):
            w_val, w_unit = ir.water_ph, "pH"
        elif pkl in ("water_nitrate_mg_l", "nitrate_mg_l", "nitrate"):
            w_val, w_unit = ir.water_nitrate_mg_l, "mg/L"
        elif pkl in ("water_chloride_meq_l", "chloride_meq_l", "chloride"):
            w_val, w_unit = ir.water_chloride_meq_l, "meq/L"
        elif pkl in ("water_tds_mg_l", "tds_mg_l", "tds"):
            w_val, w_unit = ir.water_tds_mg_l, "mg/L"

        crit = _eval_numeric(
            criterion_key="water_irrigation",
            sub_parameter=pk,
            observed=w_val,
            observed_unit=w_unit if w_val is not None else None,
            observed_origin=ir.quality_origin if w_val is not None else ObservationOrigin.UNKNOWN,
            fact=wf,
            geo_label=geo_label,
            allow_hard_on_mapped=False,
        )
        if crit.status == CriterionStatus.VIOLATED:
            hard_violations.append(crit.explanation)
        elif crit.status == CriterionStatus.MARGINAL:
            marginal_reasons.append(crit.explanation)
        criteria.append(crit)

    # ------------------------------------------------------------------
    # Criterion 6: Previous-Crop Rotation, Nutrient & Pest Carry-over
    # ------------------------------------------------------------------
    prev_crop_raw = analysis_input.cropping_history.previous_crop
    if not prev_crop_raw:
        if applicable_rotations:
            missing_farmer_keys.add("previous_crop")
        criteria.append(
            CriterionEvaluation(
                criterion_key="rotation_history",
                sub_parameter="previous_crop_rotation",
                status=CriterionStatus.UNKNOWN,
                observed_value=None,
                geographic_applicability=geo_label,
                explanation="Previous crop not provided; rotation compatibility and pest carry-over were not evaluated.",
            )
        )
    else:
        prev_code = resolve_canonical_crop_id(prev_crop_raw)
        matched_rot = None
        if prev_code:
            matched_rot = next(
                (r for r in applicable_rotations if r.companion_or_previous_crop_code == prev_code),
                None,
            )
        if matched_rot is None:
            criteria.append(
                CriterionEvaluation(
                    criterion_key="rotation_history",
                    sub_parameter="previous_crop_rotation",
                    status=CriterionStatus.UNKNOWN,
                    observed_value=prev_code or prev_crop_raw,
                    observed_origin=analysis_input.cropping_history.origin,
                    geographic_applicability=geo_label,
                    explanation=f"No approved rotation/carry-over record found between previous crop '{prev_crop_raw}' and '{crop_code}'.",
                )
            )
        else:
            tiers_used.add(matched_rot.evidence_tier)
            if matched_rot.compatibility_status == "incompatible_avoid":
                is_hard = matched_rot.evidence_tier == "tier_1" and bool(matched_rot.pest_disease_carryover)
                st = CriterionStatus.VIOLATED if is_hard else CriterionStatus.MARGINAL
                expl = (
                    f"Rotation after '{prev_crop_raw}' is marked incompatible ({matched_rot.pest_disease_carryover or matched_rot.notes or 'carry-over risk'})."
                )
                if st == CriterionStatus.VIOLATED:
                    hard_violations.append(expl)
                else:
                    marginal_reasons.append(expl)
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="rotation_history",
                        sub_parameter="previous_crop_rotation",
                        status=st,
                        observed_value=prev_code,
                        observed_origin=analysis_input.cropping_history.origin,
                        threshold_or_range=matched_rot.compatibility_status,
                        source_id=matched_rot.source_id,
                        page_or_table_ref=matched_rot.page_or_table_ref,
                        evidence_tier=matched_rot.evidence_tier,
                        is_hard_constraint=is_hard,
                        geographic_applicability=matched_rot.agro_climatic_zone_code or geo_label,
                        explanation=expl,
                        mitigation=None if st == CriterionStatus.VIOLATED else "Insert non-host break crop before planting.",
                    )
                )
            else:
                criteria.append(
                    CriterionEvaluation(
                        criterion_key="rotation_history",
                        sub_parameter="previous_crop_rotation",
                        status=CriterionStatus.OPTIMAL,
                        observed_value=prev_code,
                        observed_origin=analysis_input.cropping_history.origin,
                        threshold_or_range=matched_rot.compatibility_status,
                        source_id=matched_rot.source_id,
                        page_or_table_ref=matched_rot.page_or_table_ref,
                        evidence_tier=matched_rot.evidence_tier,
                        geographic_applicability=matched_rot.agro_climatic_zone_code or geo_label,
                        explanation=(
                            f"Approved rotation compatibility with previous crop '{prev_code}' "
                            f"({matched_rot.nutrient_interaction or 'scientifically supported'})."
                        ),
                    )
                )

    # ------------------------------------------------------------------
    # Criterion 7: Farm Area & Operational Constraints
    # ------------------------------------------------------------------
    area_facts = [
        f
        for f in applicable_facts
        if f.dimension in ("seed_rate", "spacing", "nutrient_guidance", "crop_protection")
        and any(k in f.parameter_key.lower() for k in ("area", "hectare", "operational"))
    ]
    eff_area = (
        sub.area_hectares
        if sub.area_hectares > 0
        else (
            analysis_input.calculated_area_hectares
            if analysis_input.calculated_area_hectares and analysis_input.calculated_area_hectares > 0
            else analysis_input.declared_area_hectares
        )
    )
    area_origin = (
        ObservationOrigin.DERIVED_SPATIAL
        if (analysis_input.calculated_area_hectares and analysis_input.calculated_area_hectares > 0)
        else (ObservationOrigin.FARMER_REPORTED if analysis_input.declared_area_hectares else ObservationOrigin.UNKNOWN)
    )
    for af in area_facts:
        _record_fact_used(af)
        if eff_area is None or eff_area <= 0:
            missing_farmer_keys.add("farm_area_hectares")
        crit = _eval_numeric(
            criterion_key="farm_area_operational",
            sub_parameter=af.parameter_key,
            observed=eff_area if (eff_area and eff_area > 0) else None,
            observed_unit="ha" if (eff_area and eff_area > 0) else None,
            observed_origin=area_origin,
            fact=af,
            geo_label=geo_label,
            missing_farmer_key="farm_area_hectares",
        )
        if crit.status == CriterionStatus.VIOLATED:
            hard_violations.append(crit.explanation)
        elif crit.status == CriterionStatus.MARGINAL:
            marginal_reasons.append(crit.explanation)
        criteria.append(crit)

    # ------------------------------------------------------------------
    # Minimum Evidence Gate & Sub-area Suitability Determination
    # ------------------------------------------------------------------
    scw_count = sum(1 for d in ("soil", "climate", "water_irrigation") if d in approved_tier12_dims)
    has_season_ok = "season_sowing" in approved_tier12_dims
    geo_blocked = "applicable_geographic_evidence" in missing_institutional or "zone_specific_agronomic_evidence" in missing_institutional

    if not has_season_ok:
        missing_institutional.append("approved_season_evidence")
    if scw_count < 2:
        missing_institutional.append("approved_soil_climate_water_evidence_min_2_of_3")

    if hard_violations:
        sub_state = SuitabilityState.UNSUITABLE
    elif not (has_season_ok and scw_count >= 2) or geo_blocked:
        sub_state = SuitabilityState.INSUFFICIENT_EVIDENCE
        if not unresolved_reasons:
            unresolved_reasons.append(
                "Minimum evidence gate not met: requires approved season evidence plus at least 2 of soil, climate, and water with applicable geography."
            )
    else:
        essential_unknown = any(
            c.status == CriterionStatus.UNKNOWN and c.criterion_key in ("season_sowing", "soil", "climate", "water_irrigation")
            for c in criteria
        )
        if marginal_reasons or essential_unknown or has_active_conflict:
            sub_state = SuitabilityState.CONDITIONAL
            if has_active_conflict:
                marginal_reasons.append("Unresolved conflicting source records exist for this crop.")
        else:
            sub_state = SuitabilityState.SUITABLE

    return {
        "zone_eval": ZoneSubfieldEvaluation(
            zone_code=sub.zone_code,
            zone_name=sub.zone_name,
            soil_mapping_unit_code=sub.smu_code,
            area_hectares=round(sub.area_hectares, 4),
            area_percent=round(sub.area_percent, 2),
            suitability_state=sub_state,
            criteria=criteria,
            hard_constraint_violations=hard_violations,
            marginal_reasons=marginal_reasons,
            unresolved_reasons=unresolved_reasons,
        ),
        "criteria": criteria,
        "missing_farmer_keys": missing_farmer_keys,
        "missing_institutional": missing_institutional,
        "approved_tier12_dims": approved_tier12_dims,
        "tiers_used": tiers_used,
        "geo_scopes_used": geo_scopes_used,
        "facts_used": applicable_facts,
        "has_unresolved_conflict": has_active_conflict,
    }


def _compute_confidence(
    *,
    tiers_used: set[str],
    geo_scopes_used: set[str],
    approved_dims: set[str],
    stale_excluded_count: int,
    unresolved_conflicts_count: int,
    has_lab_soil: bool,
    has_mapped_soil: bool,
    has_missing_spatial: bool,
    has_any_approved: bool,
) -> EvidenceConfidenceAssessment:
    if not has_any_approved or (not tiers_used and len(approved_dims) == 0):
        return EvidenceConfidenceAssessment(
            level=EvidenceConfidenceLevel.INSUFFICIENT,
            factors={
                "tiers_present": sorted(tiers_used),
                "approved_dimensions": sorted(approved_dims),
                "stale_records_excluded": stale_excluded_count,
                "unresolved_conflicts": unresolved_conflicts_count,
                "geographic_specificity": "missing" if has_missing_spatial else "none",
            },
            explanation="No current approved agronomic evidence covers this crop for the farm context.",
        )

    if any(s in geo_scopes_used for s in ("soil_mapping_unit", "taluka", "district")):
        geo_spec = "district_or_subdistrict"
    elif "agro_climatic_zone" in geo_scopes_used and not has_missing_spatial:
        geo_spec = "agro_climatic_zone"
    elif "state" in geo_scopes_used:
        geo_spec = "state_level"
    else:
        geo_spec = "unverified"

    obs_quality = (
        "laboratory_measured"
        if has_lab_soil
        else ("mapped_250m_or_climate_prediction" if has_mapped_soil else "farmer_reported_or_partial")
    )

    if (
        "tier_1" in tiers_used
        and "tier_3" not in tiers_used
        and "legacy_unverified" not in tiers_used
        and len(approved_dims) >= 3
        and unresolved_conflicts_count == 0
        and stale_excluded_count == 0
        and geo_spec in ("district_or_subdistrict", "agro_climatic_zone")
    ):
        level = EvidenceConfidenceLevel.HIGH
        expl = "Backed by current Tier 1 institutional evidence with regional/zone specificity and zero unresolved conflicts."
    elif (
        ("tier_1" in tiers_used or "tier_2" in tiers_used)
        and len(approved_dims) >= 2
        and unresolved_conflicts_count == 0
    ):
        level = EvidenceConfidenceLevel.MODERATE
        expl = "Backed by approved institutional evidence, though limited by Tier 2 support, state-level scope, or observation coverage."
    else:
        level = EvidenceConfidenceLevel.LOW
        expl = "Confidence reduced due to exploratory Tier 3 records, unresolved source conflicts, stale records, or sparse coverage."

    return EvidenceConfidenceAssessment(
        level=level,
        factors={
            "tiers_present": sorted(tiers_used),
            "approved_dimensions": sorted(approved_dims),
            "approved_dimensions_count": len(approved_dims),
            "geographic_specificity": geo_spec,
            "temporal_validity": "stale_records_excluded" if stale_excluded_count > 0 else "current",
            "stale_records_excluded": stale_excluded_count,
            "unresolved_conflicts": unresolved_conflicts_count,
            "observation_quality": obs_quality,
        },
        explanation=expl,
    )


def _freshness_ordinal(facts: List[CropKnowledgeFactModel]) -> int:
    best = 0
    for f in facts:
        dt = f.reviewed_at.date() if f.reviewed_at else (f.valid_from or date(1970, 1, 1))
        val = dt.year * 10000 + dt.month * 100 + dt.day
        if val > best:
            best = val
    return best


def _run_deterministic_engine(
    db: Session,
    *,
    analysis_input: TypedAnalysisInput,
    run_id: str,
    evaluated_at: datetime,
    facts_rows: List[CropKnowledgeFactModel],
    cycles_rows: List[CropKnowledgeCycleModel],
    varieties_rows: List[CropVarietyModel],
    rotations_rows: List[CropRotationIntercroppingModel],
    conflicts_rows: List[CropKnowledgeConflictModel],
    knowledge_snapshot_version: str,
) -> Tuple[RecommendationRunResponse, Dict[str, Any]]:
    adate = analysis_input.analysis_date
    today = adate

    # Filter active, approved, non-stale facts/cycles/varieties/rotations
    active_facts: List[CropKnowledgeFactModel] = []
    stale_by_crop: Dict[str, int] = {}
    for f in facts_rows:
        if f.review_status != "approved":
            continue
        if (f.valid_to is not None and f.valid_to < today) or (f.valid_from is not None and f.valid_from > today):
            stale_by_crop[f.canonical_crop_code] = stale_by_crop.get(f.canonical_crop_code, 0) + 1
            continue
        temp_st = getattr(f, "temporal_status", "current") or "current"
        app_yr = getattr(f, "applicable_year", None)
        if temp_st in ("historical_unconfirmed", "archived_seasonal"):
            stale_by_crop[f.canonical_crop_code] = stale_by_crop.get(f.canonical_crop_code, 0) + 1
            continue
        if temp_st == "archived_2025" and today.year > (app_yr or 2025):
            stale_by_crop[f.canonical_crop_code] = stale_by_crop.get(f.canonical_crop_code, 0) + 1
            continue
        active_facts.append(f)

    active_cycles = [
        c for c in cycles_rows if c.review_status == "approved"
    ]
    active_varieties = [
        v
        for v in varieties_rows
        if v.review_status == "approved"
        and (v.valid_to is None or v.valid_to >= today)
        and (v.valid_from is None or v.valid_from <= today)
    ]
    active_rotations = [
        r for r in rotations_rows if r.review_status == "approved"
    ]
    unresolved_conflicts = [c for c in conflicts_rows if c.status == "unresolved"]

    # Resolve target crops cleanly
    unresolved_aliases: List[Dict[str, Any]] = []
    if analysis_input.target_crops:
        eval_crop_codes: List[str] = []
        seen_codes: set[str] = set()
        for raw_c in analysis_input.target_crops:
            code = resolve_canonical_crop_id(raw_c, db=db)
            if not code or code not in CANONICAL_CROP_BY_CODE:
                unresolved_aliases.append(
                    {
                        "raw_crop": raw_c,
                        "status": "unresolved_or_ambiguous",
                        "reason": f"'{raw_c}' does not resolve cleanly to an unambiguous canonical crop ID.",
                    }
                )
            elif code not in seen_codes:
                seen_codes.add(code)
                eval_crop_codes.append(code)
    else:
        eval_crop_codes = [s.canonical_code for s in MAHARASHTRA_CANONICAL_CROPS]

    season_ctx = _derive_season_context(db, analysis_input, active_facts)
    subareas = _build_subareas(analysis_input)
    zone_codes = {s.zone_code for s in subareas if s.zone_code}

    eligible_pool: List[CropRecommendationCandidate] = []
    hard_excluded: List[CropRecommendationCandidate] = []
    insufficient_pool: List[CropRecommendationCandidate] = []
    farmer_input_agg: Dict[str, set[str]] = {}

    has_lab_soil = analysis_input.soil_observations.laboratory is not None
    has_mapped_soil = analysis_input.soil_observations.mapped is not None
    has_missing_spatial = bool(analysis_input.administrative_context.missing_spatial_dimensions)

    for crop_code in eval_crop_codes:
        spec = CANONICAL_CROP_BY_CODE[crop_code]
        crop_facts = [f for f in active_facts if f.canonical_crop_code == crop_code]
        crop_cycles = [c for c in active_cycles if c.canonical_crop_code == crop_code]
        crop_rots = [r for r in active_rotations if r.primary_crop_code == crop_code]
        crop_confs = [c for c in unresolved_conflicts if c.canonical_crop_code == crop_code]

        sub_results = [
            _evaluate_subarea_for_crop(
                crop_code=crop_code,
                cycle_type=spec.cycle_type,
                sub=sub,
                analysis_input=analysis_input,
                season_ctx=season_ctx,
                all_crop_facts=crop_facts,
                all_crop_cycles=crop_cycles,
                all_crop_rotations=crop_rots,
                unresolved_conflicts=crop_confs,
            )
            for sub in subareas
        ]

        subfield_evals: List[ZoneSubfieldEvaluation] = [sr["zone_eval"] for sr in sub_results]
        all_criteria: List[CriterionEvaluation] = []
        missing_farmer_keys: set[str] = set()
        missing_inst: set[str] = set()
        approved_dims: set[str] = set()
        tiers_used: set[str] = set()
        geo_scopes_used: set[str] = set()
        facts_used: List[CropKnowledgeFactModel] = []
        hard_viols: List[str] = []
        mitigations: List[str] = []

        for sr in sub_results:
            all_criteria.extend(sr["criteria"])
            missing_farmer_keys.update(sr["missing_farmer_keys"])
            missing_inst.update(sr["missing_institutional"])
            approved_dims.update(sr["approved_tier12_dims"])
            tiers_used.update(sr["tiers_used"])
            geo_scopes_used.update(sr["geo_scopes_used"])
            facts_used.extend(sr["facts_used"])
            hard_viols.extend(sr["zone_eval"].hard_constraint_violations)
            for c in sr["criteria"]:
                if c.mitigation and c.mitigation not in mitigations:
                    mitigations.append(c.mitigation)

        # Deduplicate criteria cleanly while preserving order
        seen_crit_keys: set[Tuple[Any, ...]] = set()
        dedup_criteria: List[CriterionEvaluation] = []
        for c in all_criteria:
            ck = (c.criterion_key, c.sub_parameter, c.status, c.geographic_applicability, c.source_id)
            if ck not in seen_crit_keys:
                seen_crit_keys.add(ck)
                dedup_criteria.append(c)

        # Area-weighted whole-farm conservative aggregation
        suitable_pct = round(sum(ze.area_percent for ze in subfield_evals if ze.suitability_state == SuitabilityState.SUITABLE), 2)
        conditional_pct = round(sum(ze.area_percent for ze in subfield_evals if ze.suitability_state == SuitabilityState.CONDITIONAL), 2)
        unsuitable_pct = round(sum(ze.area_percent for ze in subfield_evals if ze.suitability_state == SuitabilityState.UNSUITABLE), 2)
        uneval_pct = round(sum(ze.area_percent for ze in subfield_evals if ze.suitability_state == SuitabilityState.INSUFFICIENT_EVIDENCE), 2)

        if suitable_pct >= 99.5 and unsuitable_pct == 0 and conditional_pct == 0 and uneval_pct == 0:
            whole_state = SuitabilityState.SUITABLE
        elif unsuitable_pct >= 99.5 and suitable_pct == 0 and conditional_pct == 0 and uneval_pct == 0:
            whole_state = SuitabilityState.UNSUITABLE
        elif suitable_pct == 0 and conditional_pct == 0:
            whole_state = SuitabilityState.INSUFFICIENT_EVIDENCE
        else:
            whole_state = SuitabilityState.CONDITIONAL
            if unsuitable_pct > 0 or uneval_pct > 0:
                mitigations.append(
                    f"Partial farm suitability only ({suitable_pct}% suitable, {conditional_pct}% conditional, {unsuitable_pct}% excluded, {uneval_pct}% unevaluated)."
                )

        for mk in missing_farmer_keys:
            farmer_input_agg.setdefault(mk, set()).add(crop_code)

        # Count applicable approved non-stale varieties
        applicable_varieties = [
            v
            for v in active_varieties
            if v.canonical_crop_code == crop_code
            and (
                not v.agro_climatic_zone_code
                or not zone_codes
                or v.agro_climatic_zone_code in zone_codes
            )
            and (
                not season_ctx.effective_season
                or not v.season_code
                or _normalize_season_code(v.season_code) == season_ctx.effective_season
            )
        ]

        confidence = _compute_confidence(
            tiers_used=tiers_used,
            geo_scopes_used=geo_scopes_used,
            approved_dims=approved_dims,
            stale_excluded_count=stale_by_crop.get(crop_code, 0),
            unresolved_conflicts_count=len(crop_confs),
            has_lab_soil=has_lab_soil,
            has_mapped_soil=has_mapped_soil,
            has_missing_spatial=has_missing_spatial,
            has_any_approved=bool(facts_used or crop_cycles),
        )

        # Citations collected from actually applied facts/cycles/rotations
        citations: List[Dict[str, Any]] = []
        seen_cits: set[Tuple[Any, ...]] = set()
        for cr in dedup_criteria:
            if cr.source_id or cr.evidence_tier:
                ck = (cr.source_id, cr.page_or_table_ref, cr.evidence_tier)
                if ck not in seen_cits:
                    seen_cits.add(ck)
                    citations.append(
                        {
                            "source_id": cr.source_id,
                            "page_or_table_ref": cr.page_or_table_ref,
                            "evidence_tier": cr.evidence_tier,
                            "geographic_applicability": cr.geographic_applicability,
                        }
                    )

        optimal_count = sum(1 for c in dedup_criteria if c.status == CriterionStatus.OPTIMAL)
        acceptable_count = sum(1 for c in dedup_criteria if c.status == CriterionStatus.ACCEPTABLE)
        marginal_count = sum(1 for c in dedup_criteria if c.status == CriterionStatus.MARGINAL)
        violated_count = sum(1 for c in dedup_criteria if c.status == CriterionStatus.VIOLATED)
        worst_severity = 3 if violated_count > 0 else (2 if marginal_count > 0 else (1 if acceptable_count > 0 else 0))
        best_geo_rank = min((_geo_specificity_rank(g) for g in geo_scopes_used), default=4)
        freshness = _freshness_ordinal(facts_used)

        ranking_breakdown = {
            "suitability_group": 0 if whole_state == SuitabilityState.SUITABLE else (1 if whole_state == SuitabilityState.CONDITIONAL else 2),
            "has_partial_hard_exclusion": 1 if unsuitable_pct > 0 else 0,
            "worst_criterion_severity": worst_severity,
            "suitable_area_percent": suitable_pct,
            "optimal_count": optimal_count,
            "optimal_plus_acceptable_count": optimal_count + acceptable_count,
            "marginal_count": marginal_count,
            "approved_dimensions_count": len(approved_dims),
            "best_geo_specificity_rank": best_geo_rank,
            "freshness_ordinal": freshness,
            "canonical_crop_code": crop_code,
        }

        if whole_state == SuitabilityState.SUITABLE:
            expl = f"{spec.english_name} satisfies all evaluated approved requirements across {suitable_pct}% of mapped farm area."
        elif whole_state == SuitabilityState.UNSUITABLE:
            expl = f"{spec.english_name} is excluded due to verified Tier 1 constraint violation(s): {'; '.join(dict.fromkeys(hard_viols))}."
        elif whole_state == SuitabilityState.INSUFFICIENT_EVIDENCE:
            expl = (
                f"{spec.english_name} is withheld (insufficient_evidence): lacks minimum approved season + 2-of-3 soil/climate/water "
                "or applicable geographic evidence."
            )
        else:
            expl = (
                f"{spec.english_name} is conditionally suitable ({suitable_pct}% suitable, {conditional_pct}% conditional, "
                f"{unsuitable_pct}% excluded, {uneval_pct}% unevaluated); review mitigation requirements or missing farm inputs."
            )

        candidate = CropRecommendationCandidate(
            canonical_crop_code=crop_code,
            english_name=spec.english_name,
            scientific_name=spec.scientific_name,
            marathi_name=spec.marathi_name,
            category=spec.category,
            cycle_type=spec.cycle_type,
            rank=None,
            suitability_state=whole_state,
            evidence_confidence=confidence,
            criteria=dedup_criteria,
            hard_constraint_violations=list(dict.fromkeys(hard_viols)),
            mitigation_requirements=list(dict.fromkeys(mitigations)),
            missing_farmer_inputs=sorted(missing_farmer_keys),
            missing_institutional_knowledge=sorted(missing_inst),
            subfield_evaluations=subfield_evals,
            area_summary=AreaSuitabilitySummary(
                suitable_area_percent=suitable_pct,
                conditional_marginal_area_percent=conditional_pct,
                unsuitable_area_percent=unsuitable_pct,
                unevaluated_area_percent=uneval_pct,
            ),
            approved_varieties_count=len(applicable_varieties),
            source_citations=citations,
            ranking_key_breakdown=ranking_breakdown,
            explanation=expl,
        )

        if whole_state in (SuitabilityState.SUITABLE, SuitabilityState.CONDITIONAL):
            eligible_pool.append(candidate)
        elif whole_state == SuitabilityState.UNSUITABLE:
            hard_excluded.append(candidate)
        else:
            insufficient_pool.append(candidate)

    # Lexicographical Deterministic Agronomic Ranking (no arbitrary weights or fake percentages)
    def _sort_key(c: CropRecommendationCandidate) -> Tuple[Any, ...]:
        rb = c.ranking_key_breakdown
        return (
            rb["suitability_group"],
            rb["has_partial_hard_exclusion"],
            rb["worst_criterion_severity"],
            -rb["suitable_area_percent"],
            -rb["optimal_count"],
            -rb["optimal_plus_acceptable_count"],
            rb["marginal_count"],
            -rb["approved_dimensions_count"],
            rb["best_geo_specificity_rank"],
            -rb["freshness_ordinal"],
            rb["canonical_crop_code"],
        )

    sorted_eligible = sorted(eligible_pool, key=_sort_key)[:5]
    ranked_recommendations: List[CropRecommendationCandidate] = []
    for idx, cand in enumerate(sorted_eligible, start=1):
        ranked_recommendations.append(cand.model_copy(update={"rank": idx}))

    # Progressive farmer inputs (strictly farmer-answerable items, never institutional knowledge)
    required_farmer_inputs: List[RequiredFarmerInput] = []
    for fkey in sorted(farmer_input_agg.keys()):
        meta = _FARMER_INPUT_DEFS.get(fkey)
        if not meta:
            continue
        required_farmer_inputs.append(
            RequiredFarmerInput(
                field_key=fkey,
                label=meta["label"],
                field_type=meta["field_type"],
                allowed_values=meta["allowed_values"],
                unit=meta["unit"],
                reason=meta["reason"],
                affected_crops=sorted(farmer_input_agg[fkey]),
            )
        )

    spatial_summary = {
        "geometry_type": analysis_input.geometry_type or ("Point" if analysis_input.latitude is not None else None),
        "centroid": (
            {"latitude": analysis_input.latitude, "longitude": analysis_input.longitude}
            if analysis_input.latitude is not None and analysis_input.longitude is not None
            else None
        ),
        "calculated_area_hectares": analysis_input.calculated_area_hectares,
        "declared_area_hectares": analysis_input.declared_area_hectares,
        "area_provenance": analysis_input.area_provenance,
        "administrative_hierarchy": analysis_input.administrative_context.model_dump(mode="json"),
        "agro_climatic_zone_intersections": [z.model_dump(mode="json") for z in analysis_input.agro_climatic_zone_intersections],
        "soil_mapping_units": [s.model_dump(mode="json") for s in analysis_input.soil_mapping_units],
        "missing_spatial_dimensions": analysis_input.administrative_context.missing_spatial_dimensions,
    }

    evidence_snapshot = {
        "knowledge_snapshot_version": knowledge_snapshot_version,
        "fact_ids": sorted(f.id for f in active_facts),
        "cycle_ids": sorted(c.id for c in active_cycles),
        "variety_ids": sorted(v.id for v in active_varieties),
        "rotation_ids": sorted(r.id for r in active_rotations),
        "unresolved_conflict_ids": sorted(c.id for c in unresolved_conflicts),
        "facts": [
            {
                "id": f.id,
                "canonical_crop_code": f.canonical_crop_code,
                "dimension": f.dimension,
                "parameter_key": f.parameter_key,
                "value_raw": f.value_raw,
                "unit_raw": f.unit_raw,
                "value_normalized": f.value_normalized,
                "unit_normalized": f.unit_normalized,
                "structured_value_json": f.structured_value_json,
                "source_id": f.source_id,
                "page_or_table_ref": f.page_or_table_ref,
                "supporting_passage": f.supporting_passage,
                "geographic_scope": f.geographic_scope,
                "agro_climatic_zone_code": f.agro_climatic_zone_code,
                "district_name": f.district_name,
                "taluka_name": f.taluka_name,
                "soil_mapping_unit_code": f.soil_mapping_unit_code,
                "season_code": f.season_code,
                "valid_from": f.valid_from.isoformat() if f.valid_from else None,
                "valid_to": f.valid_to.isoformat() if f.valid_to else None,
                "applicable_year": getattr(f, "applicable_year", None),
                "temporal_status": getattr(f, "temporal_status", "current") or "current",
                "evidence_tier": f.evidence_tier,
                "is_hard_constraint": f.is_hard_constraint,
                "review_status": f.review_status,
                "reviewed_at": f.reviewed_at.isoformat() if f.reviewed_at else None,
            }
            for f in active_facts
        ],
        "cycles": [
            {
                "id": c.id,
                "canonical_crop_code": c.canonical_crop_code,
                "cycle_type": c.cycle_type,
                "cycle_code": c.cycle_code,
                "cycle_label": c.cycle_label,
                "agro_climatic_zone_code": c.agro_climatic_zone_code,
                "district_name": c.district_name,
                "source_id": c.source_id,
                "page_or_table_ref": c.page_or_table_ref,
                "evidence_tier": c.evidence_tier,
                "review_status": c.review_status,
            }
            for c in active_cycles
        ],
        "varieties": [
            {
                "id": v.id,
                "canonical_crop_code": v.canonical_crop_code,
                "variety_code": v.variety_code,
                "agro_climatic_zone_code": v.agro_climatic_zone_code,
                "season_code": v.season_code,
                "valid_from": v.valid_from.isoformat() if v.valid_from else None,
                "valid_to": v.valid_to.isoformat() if v.valid_to else None,
                "review_status": v.review_status,
            }
            for v in active_varieties
        ],
        "rotations": [
            {
                "id": r.id,
                "relationship_type": r.relationship_type,
                "primary_crop_code": r.primary_crop_code,
                "companion_or_previous_crop_code": r.companion_or_previous_crop_code,
                "compatibility_status": r.compatibility_status,
                "nutrient_interaction": r.nutrient_interaction,
                "pest_disease_carryover": r.pest_disease_carryover,
                "agro_climatic_zone_code": r.agro_climatic_zone_code,
                "source_id": r.source_id,
                "page_or_table_ref": r.page_or_table_ref,
                "evidence_tier": r.evidence_tier,
                "review_status": r.review_status,
            }
            for r in active_rotations
        ],
        "conflicts": [
            {
                "id": c.id,
                "canonical_crop_code": c.canonical_crop_code,
                "dimension": c.dimension,
                "parameter_key": c.parameter_key,
                "status": c.status,
            }
            for c in unresolved_conflicts
        ],
    }

    input_hash = _canonical_json_hash(analysis_input.model_dump(mode="json"))
    evidence_hash = _canonical_json_hash(evidence_snapshot)

    response = RecommendationRunResponse(
        run_id=run_id,
        parent_run_id=analysis_input.parent_run_id,
        farm_id=analysis_input.farm_id,
        evaluated_at=evaluated_at,
        analysis_date=adate,
        engine_version=ENGINE_VERSION,
        knowledge_snapshot_version=knowledge_snapshot_version,
        input_hash=input_hash,
        evidence_snapshot_hash=evidence_hash,
        season_context=season_ctx,
        spatial_summary=spatial_summary,
        ranked_recommendations=ranked_recommendations,
        hard_excluded_candidates=hard_excluded,
        insufficient_evidence_candidates=insufficient_pool,
        required_farmer_inputs=required_farmer_inputs,
        unresolved_crop_aliases=unresolved_aliases,
        evidence_gate_summary={
            "total_evaluated_crops": len(eval_crop_codes),
            "ranked_eligible_count": len(ranked_recommendations),
            "hard_excluded_count": len(hard_excluded),
            "insufficient_evidence_count": len(insufficient_pool),
            "active_approved_facts": len(active_facts),
            "active_approved_cycles": len(active_cycles),
            "active_approved_rotations": len(active_rotations),
            "unresolved_conflicts_count": len(unresolved_conflicts),
        },
    )
    return response, evidence_snapshot


def evaluate_crop_recommendations(
    db: Session,
    *,
    analysis_input: TypedAnalysisInput,
    owner_id: str,
    persist: bool = True,
) -> RecommendationRunResponse:
    """Execute deterministic crop recommendation engine and store an immutable snapshot run."""
    ensure_unified_catalogue_seeded(db)

    facts_rows = (
        db.query(CropKnowledgeFactModel)
        .filter(CropKnowledgeFactModel.review_status == "approved")
        .all()
    )
    # Phase 5C runtime rights gate: expired / denied / pending / commercial-restricted registered sources
    # must never contribute to new recommendations, without silently modifying stored facts or sources.
    from cropnet.services.api.app.models.data_foundation import (
        DatasetVersionModel as _DSVerModel,
        DataSourceRegistryModel as _SrcRegModel,
    )
    from cropnet.services.api.app.services.evidence_activation.sources_catalog import (
        check_source_rights_eligibility,
    )

    _src_by_key = {s.source_key: s for s in db.query(_SrcRegModel).all()}
    _ver_by_id = {v.id: v for v in db.query(_DSVerModel).all()}
    rights_filtered_facts: List[CropKnowledgeFactModel] = []
    for _f in facts_rows:
        _src = _src_by_key.get(_f.source_id)
        if _src is not None and not check_source_rights_eligibility(_src, reference_date=analysis_input.analysis_date)[0]:
            continue
        _ver = _ver_by_id.get(_f.dataset_version_id) if _f.dataset_version_id else None
        if _ver is not None and getattr(_ver, "rights_verified_at", None) is not None:
            if not check_source_rights_eligibility(_ver, reference_date=analysis_input.analysis_date)[0]:
                continue
        rights_filtered_facts.append(_f)
    facts_rows = rights_filtered_facts
    cycles_rows = (
        db.query(CropKnowledgeCycleModel)
        .filter(CropKnowledgeCycleModel.review_status == "approved")
        .all()
    )
    varieties_rows = (
        db.query(CropVarietyModel)
        .filter(CropVarietyModel.review_status == "approved")
        .all()
    )
    rotations_rows = (
        db.query(CropRotationIntercroppingModel)
        .filter(CropRotationIntercroppingModel.review_status == "approved")
        .all()
    )
    conflicts_rows = (
        db.query(CropKnowledgeConflictModel)
        .filter(CropKnowledgeConflictModel.status == "unresolved")
        .all()
    )

    dataset_versions = db.query(DatasetVersionModel.version_label).all()
    ds_ver_sig = ",".join(sorted({d[0] for d in dataset_versions if d and d[0]})) or "phase3_unified_kb"
    knowledge_snapshot_version = f"{ds_ver_sig}:f{len(facts_rows)}:c{len(cycles_rows)}:v{len(varieties_rows)}"

    run_id = f"rec_{uuid.uuid4().hex[:16]}"
    evaluated_at = datetime.utcnow()

    response, evidence_snapshot = _run_deterministic_engine(
        db,
        analysis_input=analysis_input,
        run_id=run_id,
        evaluated_at=evaluated_at,
        facts_rows=facts_rows,
        cycles_rows=cycles_rows,
        varieties_rows=varieties_rows,
        rotations_rows=rotations_rows,
        conflicts_rows=conflicts_rows,
        knowledge_snapshot_version=knowledge_snapshot_version,
    )

    if persist:
        row = RecommendationRunModel(
            id=run_id,
            parent_run_id=analysis_input.parent_run_id,
            owner_id=str(owner_id),
            farm_id=analysis_input.farm_id,
            engine_version=ENGINE_VERSION,
            knowledge_snapshot_version=knowledge_snapshot_version,
            analysis_date=analysis_input.analysis_date,
            season_code=response.season_context.effective_season,
            season_derivation_mode=response.season_context.derivation_status,
            input_hash=response.input_hash,
            evidence_snapshot_hash=response.evidence_snapshot_hash,
            farm_input_snapshot_json=analysis_input.model_dump(mode="json"),
            spatial_snapshot_json=response.spatial_summary,
            evidence_snapshot_json=evidence_snapshot,
            result_payload_json=response.model_dump(mode="json"),
            created_at=evaluated_at,
        )
        db.add(row)
        db.commit()

    return response


def get_recommendation_run(
    db: Session,
    *,
    run_id: str,
    owner_id: str,
) -> Optional[RecommendationRunResponse]:
    """Retrieve a saved recommendation run enforcing owner access."""
    row = db.query(RecommendationRunModel).filter(RecommendationRunModel.id == run_id).first()
    if row is None:
        return None
    if str(row.owner_id) != str(owner_id):
        raise PermissionError("You do not have permission to access this recommendation run.")
    return RecommendationRunResponse(**row.result_payload_json)


def list_farm_recommendation_history(
    db: Session,
    *,
    farm_id: str,
    owner_id: str,
    limit: int = 20,
) -> List[RecommendationHistoryItem]:
    """List saved immutable recommendation runs for an owned farm."""
    rows = (
        db.query(RecommendationRunModel)
        .filter(
            RecommendationRunModel.farm_id == farm_id,
            RecommendationRunModel.owner_id == str(owner_id),
        )
        .order_by(RecommendationRunModel.created_at.desc())
        .limit(min(max(limit, 1), 100))
        .all()
    )
    items: List[RecommendationHistoryItem] = []
    for r in rows:
        payload = r.result_payload_json or {}
        ranked = payload.get("ranked_recommendations") or []
        excluded = payload.get("hard_excluded_candidates") or []
        insuff = payload.get("insufficient_evidence_candidates") or []
        items.append(
            RecommendationHistoryItem(
                run_id=r.id,
                parent_run_id=r.parent_run_id,
                farm_id=r.farm_id,
                evaluated_at=r.created_at,
                analysis_date=r.analysis_date,
                engine_version=r.engine_version,
                knowledge_snapshot_version=r.knowledge_snapshot_version,
                season_code=r.season_code,
                ranked_count=len(ranked),
                excluded_count=len(excluded),
                insufficient_evidence_count=len(insuff),
                top_crops=[c.get("canonical_crop_code") for c in ranked if c.get("canonical_crop_code")],
            )
        )
    return items


def replay_recommendation_run(
    db: Session,
    *,
    run_id: str,
    owner_id: str,
) -> Dict[str, Any]:
    """Deterministically reproduce a historical run from its saved input & evidence snapshots without mutating history."""
    row = db.query(RecommendationRunModel).filter(RecommendationRunModel.id == run_id).first()
    if row is None:
        raise ValueError(f"Recommendation run '{run_id}' not found.")
    if str(row.owner_id) != str(owner_id):
        raise PermissionError("You do not have permission to replay this recommendation run.")

    saved_input = TypedAnalysisInput(**row.farm_input_snapshot_json)
    snap = row.evidence_snapshot_json or {}

    facts_rows: List[CropKnowledgeFactModel] = []
    for f in snap.get("facts", []):
        facts_rows.append(
            CropKnowledgeFactModel(
                id=f["id"],
                canonical_crop_code=f["canonical_crop_code"],
                dimension=f["dimension"],
                parameter_key=f["parameter_key"],
                value_raw=f["value_raw"],
                unit_raw=f.get("unit_raw"),
                value_normalized=f.get("value_normalized"),
                unit_normalized=f.get("unit_normalized"),
                structured_value_json=f.get("structured_value_json"),
                source_id=f.get("source_id"),
                page_or_table_ref=f.get("page_or_table_ref"),
                supporting_passage=f.get("supporting_passage"),
                geographic_scope=f.get("geographic_scope", "agro_climatic_zone"),
                agro_climatic_zone_code=f.get("agro_climatic_zone_code"),
                district_name=f.get("district_name"),
                taluka_name=f.get("taluka_name"),
                soil_mapping_unit_code=f.get("soil_mapping_unit_code"),
                season_code=f.get("season_code"),
                valid_from=date.fromisoformat(f["valid_from"]) if f.get("valid_from") else None,
                valid_to=date.fromisoformat(f["valid_to"]) if f.get("valid_to") else None,
                applicable_year=f.get("applicable_year"),
                temporal_status=f.get("temporal_status", "current"),
                evidence_tier=f["evidence_tier"],
                is_hard_constraint=bool(f.get("is_hard_constraint")),
                review_status=f["review_status"],
                reviewed_at=datetime.fromisoformat(f["reviewed_at"]) if f.get("reviewed_at") else None,
            )
        )

    cycles_rows = [
        CropKnowledgeCycleModel(
            id=c["id"],
            canonical_crop_code=c["canonical_crop_code"],
            cycle_type=c["cycle_type"],
            cycle_code=c["cycle_code"],
            cycle_label=c["cycle_label"],
            agro_climatic_zone_code=c.get("agro_climatic_zone_code"),
            district_name=c.get("district_name"),
            source_id=c.get("source_id"),
            page_or_table_ref=c.get("page_or_table_ref"),
            evidence_tier=c["evidence_tier"],
            review_status=c["review_status"],
        )
        for c in snap.get("cycles", [])
    ]

    varieties_rows = [
        CropVarietyModel(
            id=v["id"],
            canonical_crop_code=v["canonical_crop_code"],
            variety_code=v["variety_code"],
            variety_name=v["variety_code"],
            releasing_institution="snapshot",
            source_id="snapshot",
            agro_climatic_zone_code=v.get("agro_climatic_zone_code"),
            season_code=v.get("season_code"),
            valid_from=date.fromisoformat(v["valid_from"]) if v.get("valid_from") else None,
            valid_to=date.fromisoformat(v["valid_to"]) if v.get("valid_to") else None,
            review_status=v["review_status"],
        )
        for v in snap.get("varieties", [])
    ]

    rotations_rows = [
        CropRotationIntercroppingModel(
            id=r["id"],
            relationship_type=r["relationship_type"],
            primary_crop_code=r["primary_crop_code"],
            companion_or_previous_crop_code=r["companion_or_previous_crop_code"],
            compatibility_status=r["compatibility_status"],
            nutrient_interaction=r.get("nutrient_interaction"),
            pest_disease_carryover=r.get("pest_disease_carryover"),
            agro_climatic_zone_code=r.get("agro_climatic_zone_code"),
            source_id=r.get("source_id"),
            page_or_table_ref=r.get("page_or_table_ref"),
            evidence_tier=r["evidence_tier"],
            review_status=r["review_status"],
        )
        for r in snap.get("rotations", [])
    ]

    conflicts_rows = [
        CropKnowledgeConflictModel(
            id=c["id"],
            canonical_crop_code=c["canonical_crop_code"],
            dimension=c["dimension"],
            parameter_key=c["parameter_key"],
            applicability_key="snapshot",
            fact_a_id="a",
            fact_b_id="b",
            value_a="a",
            value_b="b",
            status=c["status"],
        )
        for c in snap.get("conflicts", [])
    ]

    replayed, _ = _run_deterministic_engine(
        db,
        analysis_input=saved_input,
        run_id=row.id,
        evaluated_at=row.created_at,
        facts_rows=facts_rows,
        cycles_rows=cycles_rows,
        varieties_rows=varieties_rows,
        rotations_rows=rotations_rows,
        conflicts_rows=conflicts_rows,
        knowledge_snapshot_version=row.knowledge_snapshot_version,
    )

    saved_ranked = [
        (c.get("canonical_crop_code"), c.get("rank"), c.get("suitability_state"))
        for c in (row.result_payload_json or {}).get("ranked_recommendations", [])
    ]
    replayed_ranked = [
        (c.canonical_crop_code, c.rank, c.suitability_state.value)
        for c in replayed.ranked_recommendations
    ]
    return {
        "run_id": row.id,
        "deterministic_match": saved_ranked == replayed_ranked and row.input_hash == replayed.input_hash,
        "saved_ranked": saved_ranked,
        "replayed_ranked": replayed_ranked,
        "replayed_response": replayed.model_dump(mode="json"),
    }
