"""
CropNet AI — Deterministic Water Availability, Quality & Irrigation Evaluator.

Evaluates crop hydrological feasibility from CropKnowledge water requirements,
provides pomegranate Bahar daily tree schedules from daily_water_table, enforces
decoupled chickpea irrigation frameworks, evaluates verified irrigation water
quality compatibility (EC, Boron), and keeps hard exclusions strictly Tier-1 gated.
"""
import re
from typing import List, Dict, Optional, Any
from cropnet.services.api.app.schemas.agriculture_intelligence import (
    FarmContextInput,
    AppliedRuleRecord,
    EvidenceTier,
    EnforcementLevel,
    CitationMetadata
)
from cropnet.services.api.app.schemas.crop import CropFullProfileResponse
from cropnet.services.api.app.services.agriculture_intelligence.evidence_gate import EvidenceGate


def _extract_water_ec_limit(salinity_text: Optional[str]) -> Optional[float]:
    if not salinity_text:
        return None
    m = re.search(r"EC\s*(?:<|up to|<=)\s*([0-9]+(?:\.[0-9]+)?)\s*dS/m", salinity_text, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


def _compute_mrig_oct_range(schedule: List[Dict[str, Any]], tree_age: int) -> Optional[str]:
    """Compute Met Weeks 40-44 L/tree/day range directly from daily_water_table schedule."""
    if not schedule:
        return None
    age_key = f"year_{min(max(tree_age, 1), 5)}"
    oct_vals: List[float] = []
    for row in schedule:
        mw = row.get("mw")
        if isinstance(mw, int) and 40 <= mw <= 44:
            val = row.get(age_key)
            if val is None:
                val = row.get("year_4") or row.get("year_5")
            if isinstance(val, (int, float)):
                oct_vals.append(float(val))
    if not oct_vals:
        return None
    return f"{min(oct_vals):.1f} to {max(oct_vals):.1f} L/tree/day (Met Weeks 40–44 in Mrig Bahar)"


class WaterEvaluationResult:
    def __init__(self, crop_id: str):
        self.crop_id = crop_id
        self.is_disqualified: bool = False
        self.limiting_factors: List[str] = []
        self.warnings: List[str] = []
        self.missing_parameters: List[str] = []
        self.unsupported_parameters: List[str] = []
        self.irrigation_guidance: Optional[Dict[str, Any]] = None
        self.pomegranate_daily_water: Optional[Dict[str, Any]] = None
        self.applied_rules: List[AppliedRuleRecord] = []


class WaterAvailabilityEvaluator:
    """
    Evaluates irrigation requirements, water quality compatibility, and Bahar water schedules.
    """

    @staticmethod
    def evaluate(
        ctx: FarmContextInput,
        profile: CropFullProfileResponse,
        citation: Optional[CitationMetadata] = None
    ) -> WaterEvaluationResult:
        res = WaterEvaluationResult(crop_id=profile.id)
        crop_id = profile.id
        wat_req = profile.water
        primary_src_id = profile.sources[0].id if (profile.sources and len(profile.sources) > 0) else None
        wat_src_id = wat_req.source_id if wat_req and wat_req.source_id else primary_src_id
        raw_wat_tier = EvidenceGate.get_tier(wat_src_id)
        wat_tier = EvidenceGate.get_tier(wat_src_id, wat_req.evidence_status if wat_req else None)

        if wat_req and (
            wat_req.annual_water_requirement_mm_min is None or wat_req.annual_water_requirement_mm_max is None
        ):
            res.unsupported_parameters.append("annual_water_requirement_mm")

        # -------------------------------------------------------------
        # 1. Sugarcane Hydrological & Seasonal Water Constraint
        # -------------------------------------------------------------
        if crop_id == "sugarcane":
            capacity = (ctx.irrigation_capacity or "").lower()
            source = (ctx.irrigation_source or "").lower()
            query_lower = (ctx.user_query or "").lower()
            alt_summer = (ctx.alternative_summer_irrigation or "").strip().lower()

            if ctx.irrigation_available is False:
                res.is_disqualified = False
                msg = (
                    "Hydrological advisory: Sugarcane requires 1500–2500 mm of water throughout its 12–18 month duration "
                    "(MPKV PoP 2023 / ICAR-IISR 2022). Rainfed cultivation in semi-arid Maharashtra carries severe moisture stress "
                    "risks and substantial yield reduction without supplemental irrigation, though microclimates with high rainfall (> 1500 mm) "
                    "or deep Vertisols with high moisture retention can sustain biomass. Assured supplemental irrigation is strongly advised."
                )
                res.warnings.append(msg)
                res.limiting_factors.append(
                    "High water requirement (1500–2500 mm) without assured irrigation carries high risk of moisture stress and yield loss."
                )
                res.missing_parameters.append("supplemental_irrigation_plan")
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_SUGARCANE_RAINFED_DISQUALIFICATION",
                    domain="Irrigation Intelligence",
                    parameter_checked="irrigation_available",
                    rule_statement="Sugarcane has high water demand (1500–2500 mm); rainfed cultivation carries severe moisture stress risk without supplemental irrigation",
                    condition_met=False,
                    evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                    citation=citation,
                    claim_verification_status="CONDITIONALLY_SUPPORTED",
                    source_id="mpkv_research_2023",
                    document_title="MPKV Research Recommendations 2023",
                    section_or_pages="Rec. 3",
                    supporting_statement="Recommends drip micro-irrigation for Suru sugarcane with trash mulching for higher cane and sugar yield.",
                    applicability_conditions="irrigation_available is False",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))
            else:
                has_seasonal_risk = (
                    "dry_by_february" in capacity
                    or "seasonal" in capacity
                    or "february" in source
                    or "runs dry" in query_lower
                    or "आटते" in query_lower
                    or "seasonal" in source
                    or (ctx.proposed_sowing_date and "-02-" in ctx.proposed_sowing_date and "perennial" not in capacity)
                )
                if has_seasonal_risk:
                    if alt_summer and alt_summer not in ("none", "no", "false", "unavailable"):
                        res.applied_rules.append(AppliedRuleRecord(
                            rule_id="RULE_SUGARCANE_SUMMER_WATER_MITIGATED",
                            domain="Irrigation Intelligence",
                            parameter_checked="alternative_summer_irrigation",
                            rule_statement=f"Alternative summer irrigation source confirmed ({ctx.alternative_summer_irrigation}) to cover March–May formative stage",
                            condition_met=True,
                            evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                            citation=citation,
                            claim_verification_status="CONDITIONALLY_SUPPORTED",
                            source_id="mpkv_pop_2023",
                            document_title="Package of Practices for Field Crops of Western Maharashtra",
                            section_or_pages="Compendium requires physical inspection",
                            supporting_statement="Supplemental summer irrigation mitigates dry-season moisture stress.",
                            applicability_conditions="alternative_summer_irrigation is provided",
                            enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                            can_trigger_disqualification=False
                        ))
                    elif alt_summer in ("none", "no", "false", "unavailable"):
                        msg = (
                            "Hydrological risk: Primary water source is seasonal and NO alternative summer irrigation "
                            "source is available during March–May peak evaporative demand for Sugarcane."
                        )
                        res.warnings.append(msg)
                        res.limiting_factors.append(msg)
                        res.applied_rules.append(AppliedRuleRecord(
                            rule_id="RULE_SUGARCANE_SUMMER_WATER_DEPLETION",
                            domain="Irrigation Intelligence",
                            parameter_checked="alternative_summer_irrigation",
                            rule_statement=msg,
                            condition_met=False,
                            evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                            citation=citation,
                            claim_verification_status="CONDITIONALLY_SUPPORTED",
                            source_id="mpkv_pop_2023",
                            document_title="Package of Practices for Field Crops of Western Maharashtra",
                            section_or_pages="Compendium requires physical inspection",
                            supporting_statement="Summer moisture stress severely restricts tillering and cane yield without supplemental water.",
                            applicability_conditions="alternative_summer_irrigation == 'none'",
                            enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                            can_trigger_disqualification=False
                        ))
                    else:
                        res.is_disqualified = False
                        msg = (
                            "Hydrological risk / Conditional constraint: Sugarcane requires assured water throughout its 12–18 month duration "
                            "(1000–1500 mm under drip, 2000–3000 mm under furrow per MPKV PoP 2023). A seasonal water source that depletes "
                            "before or during the summer tillering and stem elongation phase (March–May) creates acute moisture stress, "
                            "unless supplemental alternative irrigation (e.g. farm ponds / shet tale, canal rotation turns, or tankers) is available. "
                            "Evaluate alternative summer irrigation before proceeding."
                        )
                        res.warnings.append(msg)
                        res.limiting_factors.append(
                            "Seasonal water depletion during summer tillering/formative stage (March–May) causes severe moisture deficit unless alternative irrigation is available."
                        )
                        res.missing_parameters.append("alternative_summer_irrigation")
                        res.applied_rules.append(AppliedRuleRecord(
                            rule_id="RULE_SUGARCANE_SUMMER_WATER_DEPLETION",
                            domain="Irrigation Intelligence",
                            parameter_checked="irrigation_capacity",
                            rule_statement="Sugarcane requires perennial water; evaluate alternative summer irrigation sources (farm ponds, canal turns, tankers) during March–May tillering",
                            condition_met=False,
                            evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                            citation=citation,
                            claim_verification_status="CONDITIONALLY_SUPPORTED",
                            source_id="mpkv_pop_2023",
                            document_title="Package of Practices for Field Crops of Western Maharashtra",
                            section_or_pages="Compendium requires physical inspection",
                            supporting_statement="Summer moisture stress severely restricts tillering and cane yield unless supplemental water is provided.",
                            applicability_conditions="seasonal water capacity with summer moisture deficit",
                            enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                            can_trigger_disqualification=False
                        ))

        # -------------------------------------------------------------
        # 2. Pomegranate Bahar-Specific Daily Water Schedules
        # -------------------------------------------------------------
        elif crop_id == "pomegranate":
            if ctx.water_scarcity_period and "february" in ctx.water_scarcity_period.lower():
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_POMEGRANATE_BAHAR_SELECTION_WATER_SCARCITY",
                    domain="Irrigation Intelligence",
                    parameter_checked="water_scarcity_period",
                    rule_statement="Hasta Bahar is recommended under summer water scarcity; Ambia Bahar requires peak summer water",
                    condition_met=True,
                    evidence_tier=EvidenceTier.VERIFIED,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id="icar_nrcp_manage_2022",
                    document_title="Pomegranate Cultivation, Processing and Value Addition",
                    section_or_pages="pp. 45–46",
                    supporting_statement="Hasta Bahar is recommended where summer water is scarce; Ambia Bahar requires peak summer water.",
                    applicability_conditions="water_scarcity_period post_february",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))
                res.irrigation_guidance = {
                    "recommended_bahar": "Hasta Bahar (हस्त बहार)",
                    "disqualified_bahar": "Ambia Bahar (आंबिया बहार)",
                    "rationale": (
                        "Hasta Bahar flowers in Sept–Oct and harvests in Feb–March before acute summer drought. "
                        "Ambia Bahar flowers in Jan–Feb and requires intensive drip irrigation (up to 54–70 L/tree/day) "
                        "during peak summer heat (March–May)."
                    )
                }

            dwt = wat_req.daily_water_table if wat_req else None
            if dwt and ctx.target_bahar:
                bahar_key = ctx.target_bahar.lower()
                age = ctx.tree_age_years or 4
                if bahar_key in dwt:
                    bahar_data = dwt[bahar_key]
                    schedule = bahar_data.get("schedule", []) if isinstance(bahar_data, dict) else []
                    oct_range = _compute_mrig_oct_range(schedule, age) if bahar_key == "mrig_bahar" else None
                    res.pomegranate_daily_water = {
                        "unit": "liters_per_tree_per_day",
                        "bahar": bahar_key,
                        "tree_age_years": age,
                        "weekly_schedule": schedule,
                        "october_range_liters_day": oct_range,
                        "annual_water_mm": None,
                        "provenance_note": "ICAR-NRCP & MANAGE (2022) Table 1–3, pp. 45–46. Annual millimeter requirement is unverified (NULL)."
                    }
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_POMEGRANATE_DAILY_WATER_SCHEDULE",
                        domain="Irrigation Intelligence",
                        parameter_checked="target_bahar",
                        rule_statement="Table 1–3: Daily water schedule in liters/tree/day indexed by age and Bahar (ICAR-NRCP 2022)",
                        condition_met=True,
                        evidence_tier=EvidenceTier.VERIFIED,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icar_nrcp_manage_2022",
                        document_title="Pomegranate Cultivation, Processing and Value Addition",
                        section_or_pages="Table 1–3, pp. 45–46",
                        supporting_statement="Daily water requirement of pomegranate tree for Mrig, Hasta and Ambia Bahar in L/tree/day.",
                        applicability_conditions="target_bahar is specified",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))

        # -------------------------------------------------------------
        # 3. Chickpea Decoupled Irrigation & Weather-Aware Advisory
        # -------------------------------------------------------------
        elif crop_id == "chickpea":
            res.irrigation_guidance = {
                "management_strategy": "DECOUPLED_FRAMEWORKS",
                "icrisat_2010_framework": {
                    "source": "ICRISAT Chickpea Seed Production Manual (2010, p. 11)",
                    "rule": "1 to 2 light irrigations total at critical physiological stages: Branching and Pod-filling."
                },
                "mpkv_2023_framework": {
                    "source": "MPKV Research Recommendations (2023, Rec. 8, pp. 2–3)",
                    "rule": "Canal-irrigated scheduling in Plain Zone Vertisols at 20–25 DAS and 60–65 DAS."
                },
                "anti_blending_warning": (
                    "Do NOT combine both into 4 irrigations. Applying 4 irrigations in heavy Vertisols causes "
                    "excessive vegetative growth, soil saturation, and destructive Fusarium wilt / collar rot."
                )
            }
            res.applied_rules.append(AppliedRuleRecord(
                rule_id="RULE_CHICKPEA_DECOUPLED_IRRIGATION_SCHEDULE",
                domain="Irrigation Intelligence",
                parameter_checked="irrigation_guidance",
                rule_statement="Decoupled presentation of ICRISAT (physiological) and MPKV (calendar) frameworks with anti-blending warning",
                condition_met=True,
                evidence_tier=EvidenceTier.VERIFIED,
                citation=citation,
                claim_verification_status="VERIFIED",
                source_id="icrisat_chickpea_2010",
                document_title="Chickpea Seed Production Manual",
                section_or_pages="p. 11",
                supporting_statement="1 to 2 light irrigations at branching and pod-filling. Higher number of irrigations leads to excessive vegetative growth.",
                applicability_conditions="chickpea irrigation planning",
                enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                can_trigger_disqualification=False
            ))

            if ctx.forecast_rain_mm_48h is not None and ctx.forecast_rain_mm_48h > 0:
                rain_amt = ctx.forecast_rain_mm_48h
                advisory_msg = (
                    f"Weather-Aware Irrigation Advisory: Meteorological forecast indicates {rain_amt} mm precipitation within the next 48 hours. "
                    "Forecast information carries probabilistic uncertainty and must be distinguished from recorded rainfall. "
                    "ICRISAT 2010 (pp. 8, 11) establishes that chickpea is acutely sensitive to soil water stagnation and collar rot. "
                    f"Field drainage is currently '{ctx.drainage or 'unverified'}'. "
                    "Guidance: Do not automatically suspend irrigation if the forecast is light and root-zone soil is dry. "
                    "However, if forecast rain is substantial, soil moisture is adequate, or drainage is poor, "
                    "postpone scheduled irrigation until the weather event concludes and ensure drainage furrows are clear to prevent water stagnation."
                )
                res.warnings.append(advisory_msg)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_CHICKPEA_IRRIGATION_SUSPENSION_RAIN_FORECAST",
                    domain="Irrigation Intelligence",
                    parameter_checked="forecast_rain_mm_48h",
                    rule_statement="Conditional advisory considering forecast precipitation magnitude, probability, soil drainage, and moisture rather than automatic suspension",
                    condition_met=True,
                    evidence_tier=EvidenceTier.VERIFIED,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id="icrisat_chickpea_2010",
                    document_title="Chickpea Seed Production Manual",
                    section_or_pages="pp. 8, 11",
                    supporting_statement="Water stagnation and excessive irrigations cause collar rot and wilt.",
                    applicability_conditions="forecast_rain_mm_48h is reported",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))
                if not ctx.drainage:
                    res.missing_parameters.append("drainage")
                if not ctx.days_after_sowing and not ctx.growth_stage:
                    res.missing_parameters.append("growth_stage")

        # -------------------------------------------------------------
        # 4. Generic Crop Water Dependency & Rainfed Compatibility
        # -------------------------------------------------------------
        if ctx.irrigation_available is None:
            res.missing_parameters.append("irrigation_available")
        elif wat_req is not None and crop_id != "sugarcane":
            if ctx.irrigation_available is False and not wat_req.rainfed_suitable:
                msg = (
                    f"{profile.common_name} is not documented as rainfed-suitable "
                    f"(irrigation dependency: {wat_req.irrigation_dependency})."
                )
                res.warnings.append(msg)
                res.limiting_factors.append(msg)
                can_disqualify = EvidenceGate.can_enforce_hard_disqualification(
                    raw_wat_tier, EnforcementLevel.VERIFIED_HARD_CONSTRAINT
                ) and (wat_req.evidence_status == "verified_authoritative")
                if can_disqualify:
                    res.is_disqualified = True
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_WATER_IRRIGATED_REQUIRED_{crop_id.upper()}",
                    domain="Irrigation Intelligence",
                    parameter_checked="irrigation_available",
                    rule_statement=msg,
                    condition_met=False,
                    evidence_tier=wat_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if wat_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=wat_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=wat_req.irrigation_dependency,
                    applicability_conditions="irrigation_available is False and not rainfed_suitable",
                    enforcement_level=(
                        EnforcementLevel.VERIFIED_HARD_CONSTRAINT if can_disqualify else EnforcementLevel.CONDITIONAL_CONSTRAINT
                    ),
                    can_trigger_disqualification=can_disqualify
                ))
            elif ctx.irrigation_available is True:
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_WATER_AVAILABILITY_{crop_id.upper()}",
                    domain="Irrigation Intelligence",
                    parameter_checked="irrigation_available",
                    rule_statement=f"Irrigation access available for {profile.common_name} ({wat_req.irrigation_dependency})",
                    condition_met=True,
                    evidence_tier=wat_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if wat_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=wat_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=wat_req.irrigation_dependency,
                    applicability_conditions="irrigation_available is True",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))

        # -------------------------------------------------------------
        # 5. Irrigation Water Chemistry Compatibility (Verified Thresholds Only)
        # -------------------------------------------------------------
        if ctx.irrigation_water_boron_mg_l is not None and crop_id == "pomegranate":
            boron = ctx.irrigation_water_boron_mg_l
            if boron > 1.5:
                msg = (
                    f"Irrigation water Boron ({boron} mg/L) exceeds documented pomegranate toxicity limit "
                    "(> 1.5 ppm per ICAR-NRCP & MANAGE 2022)."
                )
                res.warnings.append(msg)
                res.limiting_factors.append(msg)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_WATER_BORON_POMEGRANATE",
                    domain="Water Quality Intelligence",
                    parameter_checked="irrigation_water_boron_mg_l",
                    rule_statement=msg,
                    condition_met=False,
                    evidence_tier=raw_wat_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id="icar_nrcp_manage_2022",
                    document_title="Pomegranate Cultivation, Processing and Value Addition",
                    section_or_pages="Site Selection",
                    supporting_statement="Boron toxicity above 1.5 ppm.",
                    applicability_conditions="irrigation_water_boron_mg_l > 1.5",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))

        if ctx.irrigation_water_ec_ds_m is not None and profile.soil:
            water_ec = ctx.irrigation_water_ec_ds_m
            max_ec = _extract_water_ec_limit(profile.soil.salinity_sensitivity)
            if max_ec is not None and water_ec > max_ec:
                msg = (
                    f"Irrigation water EC ({water_ec} dS/m) exceeds {profile.common_name} documented salinity threshold "
                    f"({max_ec} dS/m)."
                )
                res.warnings.append(msg)
                res.limiting_factors.append(msg)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_WATER_EC_{crop_id.upper()}",
                    domain="Water Quality Intelligence",
                    parameter_checked="irrigation_water_ec_ds_m",
                    rule_statement=msg,
                    condition_met=False,
                    evidence_tier=wat_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if wat_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=wat_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=profile.soil.salinity_sensitivity,
                    applicability_conditions=f"irrigation_water_ec_ds_m > {max_ec}",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))
            elif max_ec is not None and water_ec <= max_ec:
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_WATER_EC_{crop_id.upper()}_OK",
                    domain="Water Quality Intelligence",
                    parameter_checked="irrigation_water_ec_ds_m",
                    rule_statement=f"Irrigation water EC ({water_ec} dS/m) is within {profile.common_name} tolerance (<= {max_ec} dS/m)",
                    condition_met=True,
                    evidence_tier=wat_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if wat_tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=wat_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=profile.soil.salinity_sensitivity,
                    applicability_conditions=f"irrigation_water_ec_ds_m <= {max_ec}",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))

        if ctx.irrigation_water_sar is not None and ctx.irrigation_water_sar > 10.0:
            res.warnings.append(
                f"Irrigation water SAR ({ctx.irrigation_water_sar}) indicates moderate-to-high sodicity hazard (IS 11624:2019); gypsum/infiltration management advised."
            )
        if ctx.irrigation_water_rsc_meq_l is not None and ctx.irrigation_water_rsc_meq_l > 2.5:
            res.warnings.append(
                f"Irrigation water RSC ({ctx.irrigation_water_rsc_meq_l} meq/L) exceeds safe threshold (<= 2.5 meq/L per IS 11624:2019)."
            )

        return res
