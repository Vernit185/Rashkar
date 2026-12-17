"""
CropNet AI — Deterministic Decision Aggregator.

Aggregates dimensional evaluations across soil, climate, water, and regional suitability,
determines standardized machine-readable decision states, computes evidence confidence
separately from agronomic suitability, and formats grounded explanations.
"""
from typing import List
from cropnet.services.api.app.schemas.agriculture_intelligence import (
    FarmContextInput,
    DecisionState,
    CropEvaluationOutcome,
    AppliedRuleRecord,
    CitationMetadata,
    EvidenceTier,
)
from cropnet.services.api.app.schemas.crop import CropFullProfileResponse
from cropnet.services.api.app.services.agriculture_intelligence.evidence_gate import EvidenceGate
from cropnet.services.api.app.services.agriculture_intelligence.soil_evaluator import SoilEvaluationResult
from cropnet.services.api.app.services.agriculture_intelligence.climate_evaluator import ClimateEvaluationResult
from cropnet.services.api.app.services.agriculture_intelligence.water_evaluator import WaterEvaluationResult
from cropnet.services.api.app.services.agriculture_intelligence.regional_evaluator import RegionalEvaluationResult


class DecisionAggregator:
    """
    Aggregates modular evaluation results into a single CropEvaluationOutcome.
    """

    @staticmethod
    def aggregate(
        ctx: FarmContextInput,
        profile: CropFullProfileResponse,
        soil_res: SoilEvaluationResult,
        clim_res: ClimateEvaluationResult,
        water_res: WaterEvaluationResult,
        reg_res: RegionalEvaluationResult,
        citations: List[CitationMetadata]
    ) -> CropEvaluationOutcome:
        crop_id = profile.id
        limiting_factors: List[str] = []
        uncertainty_notes: List[str] = []
        missing_info: List[str] = []
        unsupported_params: List[str] = []
        all_rules: List[AppliedRuleRecord] = []

        # Collect limiting factors
        limiting_factors.extend(soil_res.limiting_factors)
        limiting_factors.extend(clim_res.limiting_factors)
        limiting_factors.extend(water_res.limiting_factors)
        limiting_factors.extend(reg_res.limiting_factors)

        # Collect warnings into uncertainty notes
        uncertainty_notes.extend(soil_res.warnings)
        uncertainty_notes.extend(clim_res.warnings)
        uncertainty_notes.extend(water_res.warnings)
        uncertainty_notes.extend(reg_res.warnings)

        # Collect missing parameters (preserve order without duplicates)
        for m in soil_res.missing_parameters + clim_res.missing_parameters + water_res.missing_parameters:
            if m and m not in missing_info:
                missing_info.append(m)

        # Collect unsupported / unverified crop parameters
        for u in soil_res.unsupported_parameters + clim_res.unsupported_parameters + water_res.unsupported_parameters:
            if u and u not in unsupported_params:
                unsupported_params.append(u)

        # Collect applied rules
        all_rules.extend(soil_res.applied_rules)
        all_rules.extend(clim_res.applied_rules)
        all_rules.extend(water_res.applied_rules)
        all_rules.extend(reg_res.applied_rules)

        # Hard disqualifications can NEVER be overridden by any other evaluator
        is_disqualified = (
            soil_res.is_disqualified
            or clim_res.is_disqualified
            or water_res.is_disqualified
            or reg_res.is_disqualified
        )
        if reg_res.disqualification_reasons:
            for r in reg_res.disqualification_reasons:
                if r not in limiting_factors:
                    limiting_factors.append(r)

        # Compute blocker and Tier-1 verification flags cleanly
        plot_constraint_failures = (
            soil_res.limiting_factors
            + clim_res.limiting_factors
            + water_res.limiting_factors
            + reg_res.disqualification_reasons
        )
        has_active_conditional_blocker = (
            len(plot_constraint_failures) > 0
            or any(
                m in (
                    "electrical_conductivity_ds_m",
                    "irrigation_water_ec_ds_m",
                    "alternative_summer_irrigation",
                    "supplemental_irrigation_plan",
                )
                for m in missing_info
            )
            or (
                "water_table_depth" in soil_res.missing_parameters
                and (ctx.drainage is not None or (ctx.standing_water_days or 0) > 0)
            )
        )

        has_any_plot_input = any(
            v is not None
            for v in (
                ctx.soil_ph,
                ctx.soil_texture,
                ctx.soil_depth_cm,
                ctx.drainage,
                ctx.electrical_conductivity_ds_m,
                ctx.irrigation_available,
            )
        )
        all_plot_verified = all(
            v is not None
            for v in (
                ctx.soil_ph,
                ctx.soil_texture,
                ctx.soil_depth_cm,
                ctx.drainage,
                ctx.irrigation_available,
            )
        )

        is_tier1_verified_crop = bool(
            profile.soil
            and profile.climate
            and profile.water
            and EvidenceGate.get_tier(profile.soil.source_id) == EvidenceTier.VERIFIED
            and EvidenceGate.get_tier(profile.climate.source_id) == EvidenceTier.VERIFIED
            and EvidenceGate.get_tier(profile.water.source_id) == EvidenceTier.VERIFIED
            and reg_res.regional_evidence_tier == EvidenceTier.VERIFIED
        )

        if is_disqualified:
            decision_state = DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT
        elif not profile.soil or not profile.climate or not profile.water:
            decision_state = DecisionState.ABSTAIN_INSUFFICIENT_EVIDENCE
        elif reg_res.regional_decision_state == DecisionState.REQUIRES_REGIONAL_VALIDATION:
            decision_state = DecisionState.REQUIRES_REGIONAL_VALIDATION
        elif clim_res.season_compatible is False:
            decision_state = DecisionState.CONDITIONALLY_SUITABLE_PENDING_DATA
        elif has_active_conditional_blocker or (has_any_plot_input and not all_plot_verified):
            decision_state = DecisionState.CONDITIONALLY_SUITABLE_PENDING_DATA
        elif reg_res.regional_decision_state == DecisionState.VERIFIED_SUITABLE or (
            all_plot_verified and is_tier1_verified_crop and not unsupported_params_blocking(missing_info)
        ):
            decision_state = DecisionState.VERIFIED_SUITABLE
        elif reg_res.regional_decision_state == DecisionState.REGIONAL_SCREENING_ONLY:
            decision_state = DecisionState.REGIONAL_SCREENING_ONLY
        else:
            decision_state = DecisionState.CONDITIONALLY_SUITABLE_PENDING_DATA

        # Separate Evidence Confidence indicator (never conflated with suitability)
        if decision_state == DecisionState.ABSTAIN_INSUFFICIENT_EVIDENCE:
            evidence_confidence = "INSUFFICIENT"
        elif is_tier1_verified_crop and reg_res.has_regional_evidence and decision_state in (
            DecisionState.VERIFIED_SUITABLE,
            DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT,
        ):
            evidence_confidence = "HIGH_VERIFIED"
        elif reg_res.has_regional_evidence and any(
            r.evidence_tier in (EvidenceTier.VERIFIED, EvidenceTier.CONDITIONALLY_SUPPORTED) for r in all_rules
        ):
            evidence_confidence = "MODERATE_CONDITIONAL"
        else:
            evidence_confidence = "LOW_UNVERIFIED"

        explanation = DecisionAggregator._synthesize_explanation(
            ctx=ctx,
            profile=profile,
            decision_state=decision_state,
            limiting_factors=limiting_factors,
            reg_res=reg_res,
        )

        return CropEvaluationOutcome(
            crop_id=crop_id,
            common_name=profile.common_name,
            scientific_name=profile.scientific_name,
            marathi_name=profile.marathi_name,
            decision_state=decision_state,
            is_disqualified=is_disqualified,
            limiting_factors=limiting_factors,
            reproductive_risk_warnings=clim_res.reproductive_risk_warnings,
            irrigation_guidance=water_res.irrigation_guidance,
            pomegranate_daily_water=water_res.pomegranate_daily_water,
            missing_information=missing_info,
            unsupported_parameters=unsupported_params,
            uncertainty_notes=uncertainty_notes,
            evidence_confidence=evidence_confidence,
            applied_rules=all_rules,
            citations=citations,
            explanation=explanation
        )

    @staticmethod
    def _synthesize_explanation(
        ctx: FarmContextInput,
        profile: CropFullProfileResponse,
        decision_state: DecisionState,
        limiting_factors: List[str],
        reg_res: RegionalEvaluationResult,
    ) -> str:
        lang = (ctx.language or "en").lower()
        crop_name = profile.marathi_name if (lang == "mr" and profile.marathi_name) else profile.common_name
        taluka = ctx.taluka.strip() if (ctx.taluka and ctx.taluka.strip()) else "the farm location"

        if lang == "mr":
            if decision_state == DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT:
                reasons = " ".join(limiting_factors)
                return f"{crop_name} हे पीक आपल्या शेतातील परिस्थितीनुसार अयोग्य ठरते. कारणे: {reasons}"
            elif decision_state == DecisionState.ABSTAIN_INSUFFICIENT_EVIDENCE:
                return f"{crop_name} पिकासाठी पुरेशी प्रमाणित कृषी माहिती उपलब्ध नसल्यामुळे स्पष्ट निष्कर्ष देता येत नाही."
            elif decision_state == DecisionState.REQUIRES_REGIONAL_VALIDATION:
                return (
                    f"{taluka} परिसरात {crop_name} पिकासाठी प्रादेशिक क्षेत्रीय पडताळणी आवश्यक आहे. "
                    "स्थानिक हवामान व मातीच्या परिस्थितीनुसार शेतपातळीवर तपासणी करणे गरजेचे आहे."
                )
            elif decision_state == DecisionState.CONDITIONALLY_SUITABLE_PENDING_DATA:
                return (
                    f"{crop_name} पिकासाठी काही मर्यादा किंवा प्रलंबित माहिती आढळली आहे. "
                    "कृपया हंगाम, जमिनीची खोली, निचरा किंवा क्षारता (EC) तपासून खात्री करावी."
                )
            elif decision_state == DecisionState.REGIONAL_SCREENING_ONLY:
                return (
                    f"{taluka} परिसरासाठी {crop_name} पिकाची शिफारस प्रादेशिक छाननीवर आधारित आहे. "
                    "स्वतःच्या शेताची माती व पाणी तपासणी करूनच लागवड करावी."
                )
            else:
                return f"{crop_name} पीक आपल्या शेतासाठी प्रमाणित निकषांनुसार अनुकूल आढळले आहे."
        else:
            if decision_state == DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT:
                reasons = " ".join(limiting_factors)
                return f"{crop_name} is disqualified as unsuitable under your farm conditions. Limiting factors: {reasons}"
            elif decision_state == DecisionState.ABSTAIN_INSUFFICIENT_EVIDENCE:
                return f"Insufficient verified agronomic evidence is available to evaluate {crop_name} reliably."
            elif decision_state == DecisionState.REQUIRES_REGIONAL_VALIDATION:
                detail = reg_res.warnings[0] if reg_res.warnings else "Localized field validation is required before planting."
                return f"{crop_name} in {taluka} requires regional validation. {detail}"
            elif decision_state == DecisionState.CONDITIONALLY_SUITABLE_PENDING_DATA:
                return (
                    f"{crop_name} is conditionally evaluated pending verification or constraint resolution. "
                    "Critical factors (such as season compatibility, soil depth, drainage, salinity EC, or summer water availability) must be confirmed."
                )
            elif decision_state == DecisionState.REGIONAL_SCREENING_ONLY:
                return (
                    f"{crop_name} in {taluka} meets regional screening suitability criteria based on macro agroecological baseline data. "
                    "This is an eligibility baseline, not plot-level verification; field soil and irrigation testing is required."
                )
            else:
                return f"{crop_name} is evaluated as verified suitable across soil, climate, seasonal, and water requirements."


def unsupported_params_blocking(missing_info: List[str]) -> bool:
    """Return True when critical plot verification fields remain missing."""
    critical = {
        "soil_ph",
        "soil_depth_cm",
        "soil_texture",
        "drainage",
        "irrigation_available",
        "electrical_conductivity_ds_m",
        "irrigation_water_ec_ds_m",
        "alternative_summer_irrigation",
        "target_season",
    }
    return any(m in critical for m in missing_info)
