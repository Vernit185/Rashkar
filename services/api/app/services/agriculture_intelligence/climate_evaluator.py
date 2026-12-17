"""
CropNet AI — Deterministic Climate, Season & Weather Evaluator.

Evaluates crop-season compatibility and Maharashtra planting windows generically
across all crops from CropKnowledge profiles, assesses ambient/forecast thermal
and rainfall suitability, and keeps hard exclusions strictly gated to Tier 1
verified scientific evidence.
"""
import logging
import re
from typing import Any, List, Optional, Tuple
from datetime import datetime, date
from cropnet.services.api.app.schemas.agriculture_intelligence import (
    FarmContextInput,
    AppliedRuleRecord,
    EvidenceTier,
    EnforcementLevel,
    CitationMetadata
)
from cropnet.services.api.app.schemas.crop import CropFullProfileResponse, CropSeasonRequirementResponse
from cropnet.services.api.app.services.agriculture_intelligence.evidence_gate import EvidenceGate

logger = logging.getLogger(__name__)

_MONTH_MAP = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


def normalize_season_name(raw: Optional[str]) -> Optional[str]:
    """Normalize season labels like 'Kharif 2025' or 'Summer (Zaid)' to canonical keys."""
    if not raw or not raw.strip():
        return None
    s = raw.strip().lower()
    if "kharif" in s:
        return "kharif"
    if "rabi" in s:
        return "rabi"
    if "summer" in s or "zaid" in s:
        return "summer"
    if "adsali" in s:
        return "adsali"
    if "pre-seasonal" in s or "preseasonal" in s:
        return "pre-seasonal"
    if "suru" in s:
        return "suru"
    if "mrig" in s:
        return "mrig bahar"
    if "hasta" in s:
        return "hasta bahar"
    if "ambe" in s or "ambia" in s:
        return "ambe bahar"
    if "annual" in s or "perennial" in s or "year-round" in s or "all" in s:
        return "annual"
    return s


def _canonical_season_group(season_key: str) -> str:
    """Map planting/season variants to broad seasonal buckets where applicable."""
    if season_key == "adsali":
        return "kharif"
    if season_key == "pre-seasonal":
        return "rabi"
    if season_key == "suru":
        return "summer"
    return season_key


def _parse_planting_window(window_str: Optional[str]) -> Optional[Tuple[Tuple[int, int], Tuple[int, int]]]:
    """
    Parse planting window text like '15 June to 15 July' or 'September to October'
    into ((start_month, start_day), (end_month, end_day)).
    """
    if not window_str:
        return None
    text = window_str.strip().lower()
    # Match 'DD Month to DD Month'
    m = re.search(
        r"(\d{1,2})\s+([a-z]+)\s+to\s+(\d{1,2})\s+([a-z]+)",
        text
    )
    if m:
        d1, m1_str, d2, m2_str = m.groups()
        m1 = _MONTH_MAP.get(m1_str)
        m2 = _MONTH_MAP.get(m2_str)
        if m1 and m2:
            return (m1, int(d1)), (m2, int(d2))

    # Match 'Month to Month'
    m_month = re.search(r"([a-z]+)\s+to\s+([a-z]+)", text)
    if m_month:
        m1 = _MONTH_MAP.get(m_month.group(1))
        m2 = _MONTH_MAP.get(m_month.group(2))
        if m1 and m2:
            return (m1, 1), (m2, 28)

    return None


def _date_in_window(d: date, start_md: Tuple[int, int], end_md: Tuple[int, int]) -> bool:
    """Check if month-day of date falls inclusively inside [start_md, end_md]."""
    md = (d.month, d.day)
    if start_md <= end_md:
        return start_md <= md <= end_md
    # Year-wrap window
    return md >= start_md or md <= end_md


def _parse_iso_date(raw_d: Any) -> Optional[date]:
    if isinstance(raw_d, datetime):
        return raw_d.date()
    if isinstance(raw_d, date):
        return raw_d
    if isinstance(raw_d, str) and raw_d.strip():
        try:
            return datetime.fromisoformat(raw_d.strip()[:10]).date()
        except ValueError:
            return None
    return None


class ClimateEvaluationResult:
    def __init__(self, crop_id: str):
        self.crop_id = crop_id
        self.is_disqualified: bool = False
        self.season_compatible: Optional[bool] = None
        self.limiting_factors: List[str] = []
        self.reproductive_risk_warnings: List[str] = []
        self.warnings: List[str] = []
        self.missing_parameters: List[str] = []
        self.unsupported_parameters: List[str] = []
        self.applied_rules: List[AppliedRuleRecord] = []


class ClimateSuitabilityEvaluator:
    """
    Evaluates season compatibility, sowing windows, and climate/weather constraints deterministically.
    """

    @staticmethod
    def evaluate(
        ctx: FarmContextInput,
        profile: CropFullProfileResponse,
        citation: Optional[CitationMetadata] = None
    ) -> ClimateEvaluationResult:
        res = ClimateEvaluationResult(crop_id=profile.id)
        clim_req = profile.climate
        crop_id = profile.id
        primary_src_id = profile.sources[0].id if (profile.sources and len(profile.sources) > 0) else None
        lang = (ctx.language or "en").lower()

        # -------------------------------------------------------------
        # 1. Generic Crop-Season Compatibility & Planting Windows (profile.seasons)
        # -------------------------------------------------------------
        target_season_norm = normalize_season_name(ctx.target_season)
        is_perennial = "perennial" in (profile.crop_type or "").lower()
        matching_season_records: List[CropSeasonRequirementResponse] = []

        if target_season_norm is None:
            res.missing_parameters.append("target_season")
        elif profile.seasons and target_season_norm != "annual" and not is_perennial:
            supported_names: List[str] = []
            supported_keys = set()
            for s in profile.seasons:
                s_key = normalize_season_name(s.season_name) or s.season_name.strip().lower()
                supported_names.append(f"{s.season_name} ({s.planting_window_maharashtra})")
                supported_keys.add(s_key)
                supported_keys.add(_canonical_season_group(s_key))
                if target_season_norm == s_key or target_season_norm == _canonical_season_group(s_key):
                    matching_season_records.append(s)

            if target_season_norm not in supported_keys:
                res.season_compatible = False
                season_src_id = profile.seasons[0].source_id or primary_src_id
                season_tier = EvidenceGate.get_tier(season_src_id)
                can_disqualify = EvidenceGate.can_enforce_hard_disqualification(
                    season_tier, EnforcementLevel.VERIFIED_HARD_CONSTRAINT
                )
                msg = (
                    f"Season incompatibility: {profile.common_name} is documented for "
                    f"{'; '.join(supported_names)}, NOT '{ctx.target_season}'."
                )
                res.limiting_factors.append(msg)
                res.warnings.append(msg)
                if can_disqualify:
                    res.is_disqualified = True
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_SEASON_COMPATIBILITY_{crop_id.upper()}",
                    domain="Seasonal Calendar Intelligence",
                    parameter_checked="target_season",
                    rule_statement=msg,
                    condition_met=False,
                    evidence_tier=season_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if season_tier == EvidenceTier.VERIFIED else "CONDITIONALLY_SUPPORTED",
                    source_id=season_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=f"Supported season(s): {'; '.join(supported_names)}",
                    applicability_conditions=f"target_season == '{ctx.target_season}'",
                    enforcement_level=(
                        EnforcementLevel.VERIFIED_HARD_CONSTRAINT if can_disqualify else EnforcementLevel.CONDITIONAL_CONSTRAINT
                    ),
                    can_trigger_disqualification=can_disqualify
                ))
            else:
                res.season_compatible = True
                season_src_id = matching_season_records[0].source_id or primary_src_id
                season_tier = EvidenceGate.get_tier(season_src_id)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_SEASON_COMPATIBILITY_{crop_id.upper()}",
                    domain="Seasonal Calendar Intelligence",
                    parameter_checked="target_season",
                    rule_statement=f"{profile.common_name} is compatible with '{ctx.target_season}' season ({matching_season_records[0].planting_window_maharashtra})",
                    condition_met=True,
                    evidence_tier=season_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if season_tier == EvidenceTier.VERIFIED else "CONDITIONALLY_SUPPORTED",
                    source_id=season_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=f"Planting window: {matching_season_records[0].planting_window_maharashtra}",
                    applicability_conditions=f"target_season matches {matching_season_records[0].season_name}",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))
        elif profile.seasons:
            res.season_compatible = True
            matching_season_records = list(profile.seasons)

        # Generic Planting Window Evaluation across ALL crops with season windows
        if ctx.proposed_sowing_date and (res.season_compatible is not False):
            sow_date = _parse_iso_date(ctx.proposed_sowing_date)
            if sow_date is not None:
                windows_to_check = matching_season_records or list(profile.seasons or [])
                parsed_windows: List[Tuple[CropSeasonRequirementResponse, Tuple[int, int], Tuple[int, int]]] = []
                for s in windows_to_check:
                    parsed = _parse_planting_window(s.planting_window_maharashtra)
                    if parsed:
                        parsed_windows.append((s, parsed[0], parsed[1]))

                if parsed_windows:
                    in_any = any(_date_in_window(sow_date, st, en) for _, st, en in parsed_windows)
                    ref_s = parsed_windows[0][0]
                    win_src_id = ref_s.source_id or primary_src_id
                    win_tier = EvidenceGate.get_tier(win_src_id)
                    if not in_any:
                        windows_desc = "; ".join(f"{s.season_name}: {s.planting_window_maharashtra}" for s, _, _ in parsed_windows)
                        if crop_id == "bajra" and target_season_norm == "kharif":
                            rule_id = "RULE_BAJRA_KHARIF_SOWING_WINDOW"
                            warn_msg = (
                                "Kharif Bajra optimum sowing window in Maharashtra is June 15 to July 15 (MPKV / ICAR). "
                                "Sowing outside this window (especially later than July 15) significantly increases downy mildew susceptibility and shoot fly damage."
                            )
                        else:
                            rule_id = f"RULE_{crop_id.upper()}_SOWING_WINDOW"
                            warn_msg = (
                                f"Proposed sowing date {sow_date.isoformat()} falls outside documented Maharashtra planting window for "
                                f"{profile.common_name} ({windows_desc})."
                            )
                        res.warnings.append(warn_msg)
                        res.applied_rules.append(AppliedRuleRecord(
                            rule_id=rule_id,
                            domain="Weather and Climate Intelligence",
                            parameter_checked="proposed_sowing_date",
                            rule_statement=warn_msg,
                            condition_met=False,
                            evidence_tier=win_tier,
                            citation=citation,
                            claim_verification_status="VERIFIED" if win_tier == EvidenceTier.VERIFIED else "CONDITIONALLY_SUPPORTED",
                            source_id=win_src_id,
                            document_title=citation.publication_title if citation else None,
                            section_or_pages=citation.section_or_pages if citation else None,
                            supporting_statement=f"Documented planting window(s): {windows_desc}",
                            applicability_conditions=f"proposed_sowing_date == '{sow_date.isoformat()}'",
                            enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                            can_trigger_disqualification=False
                        ))
                    else:
                        res.applied_rules.append(AppliedRuleRecord(
                            rule_id=f"RULE_{crop_id.upper()}_SOWING_WINDOW_OK",
                            domain="Weather and Climate Intelligence",
                            parameter_checked="proposed_sowing_date",
                            rule_statement=f"Proposed sowing date {sow_date.isoformat()} falls within Maharashtra planting window ({ref_s.planting_window_maharashtra})",
                            condition_met=True,
                            evidence_tier=win_tier,
                            citation=citation,
                            claim_verification_status="VERIFIED" if win_tier == EvidenceTier.VERIFIED else "CONDITIONALLY_SUPPORTED",
                            source_id=win_src_id,
                            document_title=citation.publication_title if citation else None,
                            section_or_pages=citation.section_or_pages if citation else None,
                            supporting_statement=ref_s.planting_window_maharashtra,
                            applicability_conditions=f"proposed_sowing_date == '{sow_date.isoformat()}'",
                            enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                            can_trigger_disqualification=False
                        ))
            else:
                logger.warning("Failed to parse proposed_sowing_date '%s'", ctx.proposed_sowing_date)

        if not clim_req:
            res.missing_parameters.append("crop_climate_requirements")
            res.unsupported_parameters.append("crop_climate_requirements")
            return res

        clim_src_id = clim_req.source_id or primary_src_id
        raw_clim_tier = EvidenceGate.get_tier(clim_src_id)
        clim_tier = EvidenceGate.get_tier(clim_src_id, clim_req.evidence_status)

        # -------------------------------------------------------------
        # 2. Reproductive Thermal Stress Thresholds (Data-Driven + Chickpea Bilingual)
        # -------------------------------------------------------------
        max_t = ctx.reproductive_temp_max_c if ctx.reproductive_temp_max_c is not None else ctx.forecast_max_temp_c
        mean_t = ctx.reproductive_temp_mean_c
        if mean_t is None and ctx.forecast_max_temp_c is not None and ctx.forecast_min_temp_c is not None:
            mean_t = (ctx.forecast_max_temp_c + ctx.forecast_min_temp_c) / 2.0

        if clim_req.temp_reproductive_max_c is not None and max_t is not None and max_t > clim_req.temp_reproductive_max_c:
            limit_t = clim_req.temp_reproductive_max_c
            if crop_id == "chickpea" and lang == "mr":
                warn_msg = (
                    f"कमाल तापमान ({max_t}°C) {limit_t:.0f}°C च्या मर्यादेपेक्षा जास्त आहे. "
                    "ICRISAT (2010, पान ३) नुसार, पुनरुत्पादन अवस्थेत (reproductive stage) कमाल तापमान ३५°C पेक्षा जास्त राहिल्यास "
                    "फूल गळ (flower drop) होते आणि घाटे धारणेत (pod set) मोठी घट येते. "
                    "(टीप: ही पुनरुत्पादन संवेदनशीलतेची मर्यादा असून झाड मरण्याची मर्यादा नाही)."
                )
            elif crop_id == "chickpea":
                warn_msg = (
                    f"Forecasted maximum daily temperature ({max_t}°C) exceeds the {limit_t:.0f}°C threshold. "
                    "According to ICRISAT (2010, p. 3), daily maximum temperature > 35°C during the "
                    "reproductive stage induces severe heat stress, causing flower drop and reduced pod set. "
                    "(Note: This is a reproductive-stage sensitivity threshold, not a universal plant mortality limit)."
                )
            else:
                warn_msg = (
                    f"Maximum temperature ({max_t}°C) exceeds documented reproductive threshold ({limit_t}°C) for {profile.common_name}."
                )
            res.reproductive_risk_warnings.append(warn_msg)
            res.applied_rules.append(AppliedRuleRecord(
                rule_id="RULE_CHICKPEA_HEAT_STRESS_35C" if crop_id == "chickpea" else f"RULE_{crop_id.upper()}_REPRODUCTIVE_HEAT",
                domain="Weather and Climate Intelligence",
                parameter_checked="forecast_max_temp_c",
                rule_statement=f"Daily max temperature > {limit_t}°C during reproductive stage risks flower drop/pod loss",
                condition_met=True,
                evidence_tier=raw_clim_tier,
                citation=citation,
                claim_verification_status="VERIFIED" if raw_clim_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                source_id=clim_src_id,
                document_title=citation.publication_title if citation else None,
                section_or_pages="p. 3" if crop_id == "chickpea" else (citation.section_or_pages if citation else None),
                supporting_statement="High temperatures during reproductive development reduce flower retention and pod set.",
                applicability_conditions=f"reproductive_temp_max_c > {limit_t}",
                enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                can_trigger_disqualification=False
            ))

        if clim_req.temp_reproductive_min_mean_c is not None and mean_t is not None and mean_t < clim_req.temp_reproductive_min_mean_c:
            limit_min = clim_req.temp_reproductive_min_mean_c
            if crop_id == "chickpea" and lang == "mr":
                warn_msg = (
                    f"सरासरी तापमान ({mean_t:.1f}°C) {limit_min:.0f}°C च्या खाली आहे. "
                    "ICRISAT (2010, पान ३) नुसार, पुनरुत्पादन अवस्थेत कमाल आणि किमान तापमानाची सरासरी १५°C पेक्षा कमी राहिल्यास "
                    "फूल गळ (flower abortion) होते आणि घाटे धारणा (pod set) लांबणीवर पडते."
                )
            elif crop_id == "chickpea":
                warn_msg = (
                    f"Mean daily temperature ({mean_t:.1f}°C) is below the {limit_min:.0f}°C threshold. "
                    "According to ICRISAT (2010, p. 3), mean daily temperature < 15°C during "
                    "the reproductive stage causes cold-induced flower abortion and delayed pod set."
                )
            else:
                warn_msg = (
                    f"Mean daily temperature ({mean_t:.1f}°C) is below reproductive threshold ({limit_min}°C) for {profile.common_name}."
                )
            res.reproductive_risk_warnings.append(warn_msg)
            res.applied_rules.append(AppliedRuleRecord(
                rule_id="RULE_CHICKPEA_COLD_STRESS_15C" if crop_id == "chickpea" else f"RULE_{crop_id.upper()}_REPRODUCTIVE_COLD",
                domain="Weather and Climate Intelligence",
                parameter_checked="mean_daily_temp_c",
                rule_statement=f"Mean daily temperature < {limit_min}°C during reproductive stage risks flower abortion/delayed pod set",
                condition_met=True,
                evidence_tier=raw_clim_tier,
                citation=citation,
                claim_verification_status="VERIFIED" if raw_clim_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                source_id=clim_src_id,
                document_title=citation.publication_title if citation else None,
                section_or_pages="p. 3" if crop_id == "chickpea" else (citation.section_or_pages if citation else None),
                supporting_statement="Low mean daily temperature during reproductive development delays pod set.",
                applicability_conditions=f"reproductive_temp_mean_c < {limit_min}",
                enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                can_trigger_disqualification=False
            ))

        # -------------------------------------------------------------
        # 3. Generic Ambient / Forecast Thermal & Annual Rainfall Checks
        # -------------------------------------------------------------
        if clim_req.temp_tolerable_min_c is None or clim_req.temp_tolerable_max_c is None:
            res.unsupported_parameters.append("temp_tolerable_bounds")
        if ctx.forecast_max_temp_c is not None and clim_req.temp_tolerable_max_c is not None:
            if ctx.forecast_max_temp_c > clim_req.temp_tolerable_max_c:
                msg = (
                    f"Forecasted max temperature ({ctx.forecast_max_temp_c}°C) exceeds documented tolerable upper limit "
                    f"({clim_req.temp_tolerable_max_c}°C) for {profile.common_name}."
                )
                res.warnings.append(msg)
                res.limiting_factors.append(msg)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_TEMP_MAX_{crop_id.upper()}",
                    domain="Weather and Climate Intelligence",
                    parameter_checked="forecast_max_temp_c",
                    rule_statement=msg,
                    condition_met=False,
                    evidence_tier=clim_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if clim_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=clim_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=f"Documented tolerable max: {clim_req.temp_tolerable_max_c}°C",
                    applicability_conditions=f"forecast_max_temp_c > {clim_req.temp_tolerable_max_c}",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))
        if ctx.forecast_min_temp_c is not None and clim_req.temp_tolerable_min_c is not None:
            if ctx.forecast_min_temp_c < clim_req.temp_tolerable_min_c:
                msg = (
                    f"Forecasted min temperature ({ctx.forecast_min_temp_c}°C) is below documented tolerable lower limit "
                    f"({clim_req.temp_tolerable_min_c}°C) for {profile.common_name}."
                )
                res.warnings.append(msg)
                res.limiting_factors.append(msg)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_TEMP_MIN_{crop_id.upper()}",
                    domain="Weather and Climate Intelligence",
                    parameter_checked="forecast_min_temp_c",
                    rule_statement=msg,
                    condition_met=False,
                    evidence_tier=clim_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if clim_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=clim_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=f"Documented tolerable min: {clim_req.temp_tolerable_min_c}°C",
                    applicability_conditions=f"forecast_min_temp_c < {clim_req.temp_tolerable_min_c}",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))

        if clim_req.annual_rainfall_min_mm is None or clim_req.annual_rainfall_max_mm is None:
            res.unsupported_parameters.append("annual_rainfall_bounds")
        elif ctx.annual_rainfall_mm is not None:
            rain_ann = ctx.annual_rainfall_mm
            r_min = clim_req.annual_rainfall_min_mm
            r_max = clim_req.annual_rainfall_max_mm
            if rain_ann < r_min:
                note = (
                    f"Observed rainfall ({rain_ann} mm) is below {profile.common_name} documented crop requirement "
                    f"({r_min}–{r_max} mm); supplemental irrigation is needed."
                )
                res.warnings.append(note)
                if ctx.irrigation_available is False:
                    res.limiting_factors.append(note)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_RAINFALL_MIN_{crop_id.upper()}",
                    domain="Weather and Climate Intelligence",
                    parameter_checked="annual_rainfall_mm",
                    rule_statement=note,
                    condition_met=(ctx.irrigation_available is True),
                    evidence_tier=clim_tier,
                    citation=citation,
                    claim_verification_status="CONDITIONAL",
                    source_id=clim_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=f"Documented annual rainfall range: {r_min}–{r_max} mm",
                    applicability_conditions=f"annual_rainfall_mm < {r_min}",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))
            elif rain_ann > r_max:
                note = (
                    f"Observed rainfall ({rain_ann} mm) exceeds documented upper range ({r_min}–{r_max} mm) "
                    f"for {profile.common_name}; drainage and disease protection required."
                )
                res.warnings.append(note)
                res.limiting_factors.append(note)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_RAINFALL_MAX_{crop_id.upper()}",
                    domain="Weather and Climate Intelligence",
                    parameter_checked="annual_rainfall_mm",
                    rule_statement=note,
                    condition_met=False,
                    evidence_tier=clim_tier,
                    citation=citation,
                    claim_verification_status="CONDITIONAL",
                    source_id=clim_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=f"Documented annual rainfall range: {r_min}–{r_max} mm",
                    applicability_conditions=f"annual_rainfall_mm > {r_max}",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))

        # -------------------------------------------------------------
        # 4. Kharif Real-Time Sowing Rain Prerequisite (Strictly Kharif)
        # -------------------------------------------------------------
        is_kharif_eval = (target_season_norm == "kharif") or (
            target_season_norm is None and any(
                normalize_season_name(s.season_name) == "kharif" for s in (profile.seasons or [])
            )
        )
        rain_received = ctx.sowing_window_rain_mm if ctx.sowing_window_rain_mm is not None else ctx.actual_recorded_rain_mm
        if is_kharif_eval and rain_received is not None and rain_received < 75.0:
            msg = (
                "Operational moisture advisory: Sowing into dry soil relying purely on 30-year historical climate averages "
                "without confirmed real-time monsoon onset will result in seed desiccation and germination failure. "
                "DO NOT SOW UNTIL MONSOON ARRIVES. Regional farm advisory recommends awaiting 75–100 mm actual soaking rainfall before Kharif sowing."
            )
            res.warnings.append(msg)
            res.limiting_factors.append(msg)
            res.applied_rules.append(AppliedRuleRecord(
                rule_id="RULE_KHARIF_SOWING_MOISTURE_GATE",
                domain="Weather and Climate Intelligence",
                parameter_checked="sowing_window_rain_mm",
                rule_statement="Awaiting 75–100 mm soaking rain before Kharif sowing is advised in regional practice; climatology != real-time forecast",
                condition_met=False,
                evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                citation=citation,
                claim_verification_status="CONDITIONALLY_SUPPORTED",
                source_id="mpkv_pop_2023",
                document_title="Package of Practices for Field Crops of Western Maharashtra",
                section_or_pages="Compendium requires physical inspection",
                supporting_statement="Sowing should be undertaken only after receiving 75–100 mm soaking rainfall.",
                applicability_conditions="sowing_window_rain_mm < 75.0",
                enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                can_trigger_disqualification=False
            ))
        elif is_kharif_eval and ctx.proposed_sowing_date and ctx.monsoon_arrived is False:
            msg = (
                "Operational moisture advisory: Sowing into dry soil relying on 30-year historical climate averages "
                "without real-time monsoon onset will result in seed desiccation and germination failure. "
                "DO NOT SOW UNTIL MONSOON ARRIVES. A minimum of 75–100 mm actual soaking rainfall is advised before sowing."
            )
            res.warnings.append(msg)
            res.limiting_factors.append(msg)
            res.applied_rules.append(AppliedRuleRecord(
                rule_id="RULE_KHARIF_SOWING_MOISTURE_GATE",
                domain="Weather and Climate Intelligence",
                parameter_checked="actual_recorded_rain_mm",
                rule_statement="Awaiting 75–100 mm soaking rain before Kharif sowing is advised in regional practice; climatology != real-time forecast",
                condition_met=False,
                evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                citation=citation,
                claim_verification_status="CONDITIONALLY_SUPPORTED",
                source_id="mpkv_pop_2023",
                document_title="Package of Practices for Field Crops of Western Maharashtra",
                section_or_pages="Compendium requires physical inspection",
                supporting_statement="Sowing should be undertaken only after receiving 75–100 mm soaking rainfall.",
                applicability_conditions="monsoon_arrived is False",
                enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                can_trigger_disqualification=False
            ))

        return res
