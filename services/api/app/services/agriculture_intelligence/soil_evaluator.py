"""
CropNet AI — Deterministic Soil Constraint Evaluator.

Evaluates soil pH, texture, depth, drainage, salinity, organic carbon,
and nutrient availability deterministically against verified crop requirements
in the CropKnowledge profile. Distinguishes unsupported/unverified crop parameters
from failed parameters, and restricts hard exclusions strictly to Tier 1 VERIFIED
sources authorized by EvidenceGate.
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


def _extract_ec_threshold(salinity_text: Optional[str]) -> Optional[float]:
    """Parse documented soil EC tolerance ceiling in dS/m when stated."""
    if not salinity_text:
        return None
    m = re.search(r"EC\s*(?:<|up to|<=)\s*([0-9]+(?:\.[0-9]+)?)\s*dS/m", salinity_text, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


def _texture_matches(farm_texture: str, candidate_list: List[str]) -> bool:
    """Case-insensitive semantic match for soil texture against crop requirements."""
    if not farm_texture or not candidate_list:
        return False
    ft = farm_texture.strip().lower()
    ft_tokens = set(re.findall(r"[a-z]+", ft))
    for cand in candidate_list:
        c = (cand or "").strip().lower()
        if not c:
            continue
        if ft == c or ft in c or c in ft:
            return True
        c_tokens = set(re.findall(r"[a-z]+", c))
        # Black Vertisol equivalence in Maharashtra soils
        if ("vertisol" in ft_tokens or "black" in ft_tokens or "clay" in ft_tokens) and (
            "vertisol" in c_tokens or ("black" in c_tokens and ("medium" in c_tokens or "deep" in c_tokens))
        ):
            return True
        # Light / sandy loam equivalence
        if ("light" in c_tokens and "soil" in c_tokens) and (
            "light" in ft_tokens or "sandy" in ft_tokens or "gravelly" in ft_tokens or "murrum" in ft_tokens
        ):
            return True
    return False


class SoilEvaluationResult:
    def __init__(self, crop_id: str):
        self.crop_id = crop_id
        self.is_disqualified: bool = False
        self.limiting_factors: List[str] = []
        self.warnings: List[str] = []
        self.missing_parameters: List[str] = []
        self.unsupported_parameters: List[str] = []
        self.applied_rules: List[AppliedRuleRecord] = []
        self.citations: List[CitationMetadata] = []


class SoilConstraintEvaluator:
    """
    Evaluates soil parameters deterministically against crop requirements.
    """

    @staticmethod
    def evaluate(
        ctx: FarmContextInput,
        profile: CropFullProfileResponse,
        citation: Optional[CitationMetadata] = None
    ) -> SoilEvaluationResult:
        res = SoilEvaluationResult(crop_id=profile.id)
        soil_req = profile.soil
        if not soil_req:
            res.missing_parameters.append("crop_soil_requirements")
            res.unsupported_parameters.append("crop_soil_requirements")
            return res

        crop_id = profile.id
        primary_src_id = profile.sources[0].id if (profile.sources and len(profile.sources) > 0) else None
        soil_src_id = soil_req.source_id or primary_src_id
        raw_source_tier = EvidenceGate.get_tier(soil_src_id)
        tier = EvidenceGate.get_tier(soil_src_id, soil_req.evidence_status)

        if soil_req.unverified_parameters:
            for up in soil_req.unverified_parameters:
                if up not in res.unsupported_parameters:
                    res.unsupported_parameters.append(up)

        # -------------------------------------------------------------
        # 1. Effective Soil Depth (Data-Driven + Verified Pomegranate Rule)
        # -------------------------------------------------------------
        if ctx.soil_depth_cm is not None:
            min_depth = soil_req.min_soil_depth_cm
            if crop_id == "pomegranate":
                if ctx.soil_depth_cm < 100.0:
                    msg = (
                        f"Effective soil depth ({ctx.soil_depth_cm} cm) is below 1 m. "
                        "According to ICAR-NRCP & MANAGE 2022 (pp. 9–10), if soil is not deep or is rocky/gravelly up to 1 m depth, "
                        "planting must be performed in pits (1m x 1m x 1m) filled with 1:1 soil:sand/murrum and organic compost. "
                        "Trench planting (0.75m x 0.75m) is restricted to soils deeper than 1 m. "
                        "Depth does not categorically disqualify the parcel, but mandates specialized pit preparation."
                    )
                    res.warnings.append(msg)
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_SOIL_DEPTH_POMEGRANATE",
                        domain="Soil Intelligence",
                        parameter_checked="soil_depth_cm",
                        rule_statement="Pit planting (1m x 1m x 1m) required when soil depth is < 1 m or rocky (ICAR-NRCP 2022, pp. 9–10)",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icar_nrcp_manage_2022",
                        document_title="Pomegranate Cultivation, Processing and Value Addition: A Training Manual",
                        section_or_pages="pp. 9–10",
                        supporting_statement="If soil is not deep or is rocky/gravelly up to 1 m depth, planting is done in pits of 1m x 1m x 1m size.",
                        applicability_conditions="soil_depth_cm < 100",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                else:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_SOIL_DEPTH_POMEGRANATE",
                        domain="Soil Intelligence",
                        parameter_checked="soil_depth_cm",
                        rule_statement="Deep soil (> 1 m) allows trench planting (0.75m x 0.75m) per ICAR-NRCP 2022",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icar_nrcp_manage_2022",
                        document_title="Pomegranate Cultivation, Processing and Value Addition: A Training Manual",
                        section_or_pages="pp. 9–10",
                        supporting_statement="In deep soils (> 1 m depth), trench planting (0.75m x 0.75m) can be practiced.",
                        applicability_conditions="soil_depth_cm >= 100",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
            elif min_depth is not None and "min_soil_depth_cm" not in (soil_req.unverified_parameters or []):
                if ctx.soil_depth_cm < min_depth:
                    msg = (
                        f"Effective soil depth ({ctx.soil_depth_cm} cm) is below recommended minimum depth "
                        f"({min_depth} cm) for {profile.common_name}."
                    )
                    res.warnings.append(msg)
                    res.limiting_factors.append(msg)
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_SOIL_DEPTH_{crop_id.upper()}",
                        domain="Soil Intelligence",
                        parameter_checked="soil_depth_cm",
                        rule_statement=msg,
                        condition_met=False,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Minimum effective soil depth requirement is {min_depth} cm.",
                        applicability_conditions=f"soil_depth_cm < {min_depth}",
                        enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                        can_trigger_disqualification=False
                    ))
                else:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_SOIL_DEPTH_{crop_id.upper()}",
                        domain="Soil Intelligence",
                        parameter_checked="soil_depth_cm",
                        rule_statement=f"Effective soil depth ({ctx.soil_depth_cm} cm) meets >= {min_depth} cm for {profile.common_name}",
                        condition_met=True,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Meets minimum soil depth of {min_depth} cm.",
                        applicability_conditions=f"soil_depth_cm >= {min_depth}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
            else:
                if "soil_depth_cm" not in res.unsupported_parameters:
                    res.unsupported_parameters.append("soil_depth_cm")
        else:
            res.missing_parameters.append("soil_depth_cm")

        # -------------------------------------------------------------
        # 2. Soil Drainage & Waterlogging Constraint
        # -------------------------------------------------------------
        drainage_val = (ctx.drainage or "").lower()
        query_val = (ctx.user_query or "").lower()
        is_poor_drainage = ("waterlog" in drainage_val or "poor" in drainage_val or "ill-drained" in drainage_val)
        is_slow_drainage = (
            "slow" in drainage_val
            or "moderate" in drainage_val
            or "sluggish" in drainage_val
            or "drains slowly" in query_val
            or "पाणी साचून" in query_val
        )

        if crop_id == "chickpea":
            has_high_water_table = (
                (ctx.water_table_depth or "").lower() in ("high", "shallow", "< 1m", "<1m", "surface", "waterlogging")
                or (ctx.water_table_depth_m is not None and ctx.water_table_depth_m < 1.0)
            )
            has_salinity = (
                (ctx.electrical_conductivity_ds_m is not None and ctx.electrical_conductivity_ds_m >= 2.0)
                or ("saline" in (ctx.soil_texture or "").lower())
                or ("salin" in drainage_val)
            )
            is_chronic_submerged = ("chronic" in drainage_val or "submerged" in drainage_val or "marsh" in drainage_val)

            if has_high_water_table or has_salinity or is_chronic_submerged:
                can_disqualify = EvidenceGate.can_enforce_hard_disqualification(
                    raw_source_tier, EnforcementLevel.VERIFIED_HARD_CONSTRAINT
                )
                res.is_disqualified = can_disqualify
                reason = (
                    "Hydrological / Salinity disqualification: Saline soil and fields with a high water table "
                    "are not suitable for chickpea (ICRISAT 2010, p. 8). Chickpea plants are highly sensitive "
                    "to poor soil aeration, water stagnation, and root rot / Fusarium wilt under shallow water tables."
                )
                res.limiting_factors.append(reason)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_DRAINAGE_CHICKPEA",
                    domain="Soil Intelligence",
                    parameter_checked="water_table_depth / salinity",
                    rule_statement="Saline soil and fields with a high water table are not suitable for chickpea (ICRISAT 2010, p. 8)",
                    condition_met=False,
                    evidence_tier=raw_source_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id="icrisat_chickpea_2010",
                    document_title="Chickpea Seed Production Manual",
                    section_or_pages="p. 8",
                    supporting_statement="Saline soil and fields with a high water table are not suitable for chickpea. Chickpea plants are highly sensitive to poor aeration in the soil.",
                    applicability_conditions="high water table (< 1 m) or saline soil condition confirmed",
                    enforcement_level=EnforcementLevel.VERIFIED_HARD_CONSTRAINT if can_disqualify else EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=can_disqualify
                ))
            elif is_poor_drainage or is_slow_drainage:
                res.is_disqualified = False
                warn_msg = (
                    f"Drainage concern reported ('{ctx.drainage or 'slow drainage'}'). "
                    "ICRISAT (2010, p. 8) establishes that chickpea requires well-aerated soil and is unsuitable for high water tables, "
                    "with water stagnation causing collar rot. However, ambiguous or slow drainage alone without confirmed high water table or salinity "
                    "does not justify hard disqualification. Clarification on field drainage furrows and water-table depth is required."
                )
                res.warnings.append(warn_msg)
                res.missing_parameters.extend(["water_table_depth", "drainage_provisions"])
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_DRAINAGE_CHICKPEA",
                    domain="Soil Intelligence",
                    parameter_checked="drainage",
                    rule_statement="Ambiguous drainage triggers diagnostic clarification of water table and aeration; does not auto-disqualify",
                    condition_met=False,
                    evidence_tier=raw_source_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id="icrisat_chickpea_2010",
                    document_title="Chickpea Seed Production Manual",
                    section_or_pages="p. 8",
                    supporting_statement="Chickpea plants are highly sensitive to poor aeration in the soil; water stagnation causes collar rot.",
                    applicability_conditions="drainage slow/poor without confirmed high water table or salinity",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))

        elif crop_id == "pomegranate":
            if is_poor_drainage or is_slow_drainage:
                res.is_disqualified = False
                msg = (
                    "Drainage risk: ICAR-NRCP 2022 (p. 3) recommends well-drained land with a moderate slope (3–5%) "
                    "for pomegranate site selection. Ill-drained or waterlogged conditions increase risks of Phytophthora root rot "
                    "and bacterial blight (Xanthomonas axonopodis pv. punicae). Raised-bed planting, broad bed furrows, or "
                    "surface drainage channels are advised to mitigate drainage risk."
                )
                res.warnings.append(msg)
                res.limiting_factors.append(
                    "Ill-drained heavy soil violates ICAR-NRCP 2022 (p. 3) site-selection guideline (well-drained land with 3–5% slope recommended); poses bacterial blight and root rot risk."
                )
                res.missing_parameters.extend(["drainage_provisions", "water_table_depth"])
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_DRAINAGE_POMEGRANATE",
                    domain="Soil Intelligence",
                    parameter_checked="drainage",
                    rule_statement="ICAR-NRCP 2022 (p. 3) recommends well-drained land (3–5% slope); ill-drained soils pose high disease risks requiring drainage interventions",
                    condition_met=False,
                    evidence_tier=raw_source_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id="icar_nrcp_manage_2022",
                    document_title="Pomegranate Cultivation, Processing and Value Addition: A Training Manual",
                    section_or_pages="p. 3",
                    supporting_statement="Select well-drained land with a moderate slope (3-5%). Performs poorly in ill-drained heavy soils.",
                    applicability_conditions="drainage in ('poor', 'waterlogged', 'ill-drained')",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))
        else:
            # Generic drainage check using crop's documented drainage_requirement
            drain_req = soil_req.drainage_requirement
            if drain_req and (is_poor_drainage or is_slow_drainage):
                msg = (
                    f"Drainage concern ('{ctx.drainage or 'slow drainage'}') for {profile.common_name}: "
                    f"crop requirement states '{drain_req}'."
                )
                res.warnings.append(msg)
                if is_poor_drainage:
                    res.limiting_factors.append(msg)
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_DRAINAGE_{crop_id.upper()}",
                    domain="Soil Intelligence",
                    parameter_checked="drainage",
                    rule_statement=msg,
                    condition_met=False,
                    evidence_tier=tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=soil_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=drain_req,
                    applicability_conditions="drainage poor or slow",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))
            elif drain_req and ctx.drainage and "well" in drainage_val:
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_DRAINAGE_{crop_id.upper()}",
                    domain="Soil Intelligence",
                    parameter_checked="drainage",
                    rule_statement=f"Well-drained field matches {profile.common_name} drainage requirement",
                    condition_met=True,
                    evidence_tier=tier,
                    citation=citation,
                    claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                    source_id=soil_src_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=drain_req,
                    applicability_conditions="drainage well-drained",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))

        if ctx.standing_water_days and ctx.standing_water_days > 0:
            if crop_id in ("pomegranate", "chickpea"):
                warn_msg = (
                    f"Standing surface water of {ctx.standing_water_days} days reported. "
                    "Primary literature (ICAR-NRCP 2022, ICRISAT 2010) establishes that water stagnation promotes root asphyxiation, "
                    "collar rot, and wilt, but does not define an empirical three-day numerical boundary. "
                    "Standing water represents an agronomic risk requiring clarification of field drainage furrows, subsoil percolation, "
                    "and water-table depth before conclusive suitability can be determined."
                )
                res.warnings.append(warn_msg)
                res.missing_parameters.extend(["drainage", "water_table_depth"])
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_DRAINAGE_RISK_{crop_id.upper()}",
                    domain="Soil Intelligence",
                    parameter_checked="standing_water_days",
                    rule_statement="Standing water duration represents an agronomic risk; duration alone does not trigger hard disqualification",
                    condition_met=True,
                    evidence_tier=raw_source_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id="icar_nrcp_manage_2022" if crop_id == "pomegranate" else "icrisat_chickpea_2010",
                    document_title="Pomegranate Cultivation, Processing and Value Addition" if crop_id == "pomegranate" else "Chickpea Seed Production Manual",
                    section_or_pages="p. 3" if crop_id == "pomegranate" else "p. 8",
                    supporting_statement="Water stagnation and poor drainage are biological risks requiring field drainage assessment",
                    applicability_conditions="standing_water_days > 0 and drainage not confirmed poor",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))
            else:
                res.warnings.append(
                    f"Standing surface water ({ctx.standing_water_days} days) poses waterlogging stress risk for {profile.common_name}."
                )
        elif not ctx.drainage:
            res.missing_parameters.extend(["drainage", "water_table_depth"])

        # -------------------------------------------------------------
        # 3. Soil pH Interpretation (Data-Driven + Verified Pomegranate/Chickpea Rules)
        # -------------------------------------------------------------
        if ctx.soil_ph is not None:
            ph = ctx.soil_ph
            if crop_id == "pomegranate":
                best_min = soil_req.ph_best_suited_min or 6.5
                best_max = soil_req.ph_best_suited_max or 7.0
                tol_max = soil_req.ph_tolerable_max or 8.5

                if best_min <= ph <= best_max:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_PH_POMEGRANATE_OPTIMUM",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=f"Soil pH {ph} is within the best-suited range of {best_min}–{best_max} (ICAR-NRCP 2022)",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icar_nrcp_manage_2022",
                        document_title="Pomegranate Cultivation, Processing and Value Addition: A Training Manual",
                        section_or_pages="p. 3",
                        supporting_statement="Light soil with pH 6.5–7.0 is most suitable for pomegranate cultivation.",
                        applicability_conditions=f"{best_min} <= pH <= {best_max}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif best_max < ph <= tol_max:
                    res.warnings.append(
                        f"Soil pH {ph} is above optimum ({best_min}–{best_max}) but within tolerable upper limit ({tol_max}). "
                        "High organic manuring and micronutrient management required (ICAR-NRCP 2022, p. 3)."
                    )
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_PH_POMEGRANATE_TOLERABLE",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=f"Soil pH {best_max}–{tol_max} is tolerable with organic manures and micronutrient management (ICAR-NRCP 2022)",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icar_nrcp_manage_2022",
                        document_title="Pomegranate Cultivation, Processing and Value Addition: A Training Manual",
                        section_or_pages="p. 3",
                        supporting_statement="Tolerates pH up to 8.5 with high organic manures and micronutrients.",
                        applicability_conditions=f"{best_max} < pH <= {tol_max}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif ph > tol_max:
                    res.warnings.append(
                        f"Soil pH {ph} is outside the documented tolerance range ({best_min}–{tol_max} per ICAR-NRCP & MANAGE 2022, p. 3). "
                        "Highly alkaline and calcareous conditions severely restrict micronutrient availability (Fe, Zn, Mn) "
                        "and induce lime-induced chlorosis. Detailed soil profiling, organic gypsum/sulfur application, "
                        "and local agronomic assessment are required before orchard establishment."
                    )
                    res.limiting_factors.append(
                        f"Soil pH {ph} exceeds documented pomegranate tolerance ceiling ({tol_max})."
                    )
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_PH_POMEGRANATE_EXTREME_ALKALINE",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=f"Soil pH > {tol_max} is outside the documented tolerance range ({best_min}–{tol_max}); requires local agronomic assessment (ICAR-NRCP 2022, p. 3)",
                        condition_met=False,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icar_nrcp_manage_2022",
                        document_title="Pomegranate Cultivation, Processing and Value Addition: A Training Manual",
                        section_or_pages="p. 3",
                        supporting_statement="Light soil with pH 6.5–7.0 is most suitable; tolerates up to 8.5 under well-managed conditions.",
                        applicability_conditions=f"pH > {tol_max}",
                        enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                        can_trigger_disqualification=False
                    ))
                elif ph < best_min:
                    if "ph_tolerable_min" not in res.unsupported_parameters:
                        res.unsupported_parameters.append("ph_tolerable_min")
                    res.warnings.append(
                        f"Soil pH {ph} is below best-suited range ({best_min}–{best_max}). Authoritative lower tolerable limit is unverified (NULL)."
                    )

            elif crop_id == "chickpea":
                best_min = soil_req.ph_best_suited_min or 6.0
                best_max = soil_req.ph_best_suited_max or 8.0
                if best_min <= ph <= best_max:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_PH_CHICKPEA_BEST_SUITED",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=f"Soil pH {ph} is within best-suited range of {best_min}–{best_max} (ICRISAT 2010)",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icrisat_chickpea_2010",
                        document_title="Chickpea Seed Production Manual",
                        section_or_pages="p. 8",
                        supporting_statement="Deep loams or silty clay loams with pH 6.0–8.0 are best suited.",
                        applicability_conditions=f"{best_min} <= pH <= {best_max}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif ph > best_max:
                    res.warnings.append(
                        f"Soil pH {ph} exceeds the best-suited range of {best_min}–{best_max} (ICRISAT 2010, p. 8). "
                        "Alkaline and calcareous soils may induce iron chlorosis and reduce Rhizobium nodulation efficiency."
                    )
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_PH_CHICKPEA_ALKALINE_ADVISORY",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=f"Soil pH > {best_max} exceeds best-suited range ({best_min}–{best_max}); may induce iron chlorosis (ICRISAT 2010, p. 8)",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icrisat_chickpea_2010",
                        document_title="Chickpea Seed Production Manual",
                        section_or_pages="p. 8",
                        supporting_statement="Deep loams or silty clay loams with pH 6.0–8.0 are best suited.",
                        applicability_conditions=f"pH > {best_max}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif ph < best_min:
                    res.warnings.append(
                        f"Soil pH {ph} is acidic (< {best_min}). Acidic soils inhibit chickpea nodulation and increase collar rot risk (ICRISAT 2010)."
                    )
            else:
                # Generic crop pH evaluation from CropSoilRequirementsResponse
                opt_min = soil_req.ph_optimum_min if soil_req.ph_optimum_min is not None else soil_req.ph_best_suited_min
                opt_max = soil_req.ph_optimum_max if soil_req.ph_optimum_max is not None else soil_req.ph_best_suited_max
                tol_min = soil_req.ph_tolerable_min
                tol_max = soil_req.ph_tolerable_max

                if opt_min is None or opt_max is None or tol_min is None or tol_max is None:
                    res.unsupported_parameters.append("soil_ph_bounds")

                if opt_min is not None and opt_max is not None and opt_min <= ph <= opt_max:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_PH_{crop_id.upper()}_OPTIMUM",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=f"Soil pH {ph} is within optimum range ({opt_min}–{opt_max}) for {profile.common_name}",
                        condition_met=True,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Optimum pH range {opt_min}–{opt_max}.",
                        applicability_conditions=f"{opt_min} <= pH <= {opt_max}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif tol_min is not None and tol_max is not None and tol_min <= ph <= tol_max:
                    res.warnings.append(
                        f"Soil pH {ph} is outside optimum ({opt_min}–{opt_max}) but within tolerable range ({tol_min}–{tol_max}) for {profile.common_name}."
                    )
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_PH_{crop_id.upper()}_TOLERABLE",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=f"Soil pH {ph} is within tolerable range ({tol_min}–{tol_max}) for {profile.common_name}",
                        condition_met=True,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Tolerable pH range {tol_min}–{tol_max}.",
                        applicability_conditions=f"{tol_min} <= pH <= {tol_max}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif (tol_min is not None and ph < tol_min) or (tol_max is not None and ph > tol_max):
                    msg = (
                        f"Soil pH {ph} is outside documented tolerance ({tol_min}–{tol_max}) for {profile.common_name}."
                    )
                    res.warnings.append(msg)
                    res.limiting_factors.append(msg)
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_PH_{crop_id.upper()}_OUTSIDE_TOLERANCE",
                        domain="Soil Intelligence",
                        parameter_checked="soil_ph",
                        rule_statement=msg,
                        condition_met=False,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="CONDITIONAL" if tier == EvidenceTier.CONDITIONALLY_SUPPORTED else "UNVERIFIED",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Documented pH tolerance is {tol_min}–{tol_max}.",
                        applicability_conditions=f"pH < {tol_min} or pH > {tol_max}",
                        enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                        can_trigger_disqualification=False
                    ))
        else:
            res.missing_parameters.append("soil_ph")

        # -------------------------------------------------------------
        # 4. Soil Texture Rules (Data-Driven + Verified Pomegranate Rule)
        # -------------------------------------------------------------
        if ctx.soil_texture:
            tex = ctx.soil_texture.strip().lower()
            if crop_id == "pomegranate":
                if "light" in tex or "sandy loam" in tex or "gravel" in tex:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_TEXTURE_POMEGRANATE_LIGHT",
                        domain="Soil Intelligence",
                        parameter_checked="soil_texture",
                        rule_statement="Light soil is verified as most suitable for pomegranate (ICAR-NRCP 2022)",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icar_nrcp_manage_2022",
                        document_title="Pomegranate Cultivation, Processing and Value Addition: A Training Manual",
                        section_or_pages="p. 3",
                        supporting_statement="Light soil is most suitable for pomegranate cultivation.",
                        applicability_conditions="texture in ('light', 'sandy loam', 'gravelly')",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif "heavy clay" in tex or "deep black" in tex or "vertisol" in tex:
                    res.warnings.append(
                        "Heavy clay / deep black Vertisols require ridge-and-furrow planting, subsoil drainage, and strict water regulation for pomegranate."
                    )
            else:
                pref = soil_req.preferred_textures or soil_req.best_suited_soil_textures or []
                acc = soil_req.acceptable_textures or []
                if not pref and not acc:
                    res.unsupported_parameters.append("soil_texture_requirement")
                elif _texture_matches(ctx.soil_texture, pref):
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_TEXTURE_{crop_id.upper()}_PREFERRED",
                        domain="Soil Intelligence",
                        parameter_checked="soil_texture",
                        rule_statement=f"Soil texture '{ctx.soil_texture}' matches preferred class for {profile.common_name}",
                        condition_met=True,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Preferred textures: {', '.join(pref)}.",
                        applicability_conditions="soil_texture in preferred_textures",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                elif _texture_matches(ctx.soil_texture, acc):
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_TEXTURE_{crop_id.upper()}_ACCEPTABLE",
                        domain="Soil Intelligence",
                        parameter_checked="soil_texture",
                        rule_statement=f"Soil texture '{ctx.soil_texture}' is acceptable for {profile.common_name}",
                        condition_met=True,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Acceptable textures: {', '.join(acc)}.",
                        applicability_conditions="soil_texture in acceptable_textures",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
                else:
                    msg = (
                        f"Soil texture '{ctx.soil_texture}' is outside documented preferred ({', '.join(pref)}) "
                        f"or acceptable ({', '.join(acc)}) classes for {profile.common_name}."
                    )
                    res.warnings.append(msg)
                    res.limiting_factors.append(msg)
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_TEXTURE_{crop_id.upper()}_MISMATCH",
                        domain="Soil Intelligence",
                        parameter_checked="soil_texture",
                        rule_statement=msg,
                        condition_met=False,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=f"Preferred: {', '.join(pref)}; Acceptable: {', '.join(acc)}.",
                        applicability_conditions="soil_texture mismatch",
                        enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                        can_trigger_disqualification=False
                    ))
        else:
            res.missing_parameters.append("soil_texture")

        # -------------------------------------------------------------
        # 5. Salinity (Electrical Conductivity) Data-Driven Risk Check
        # -------------------------------------------------------------
        q_lower = (ctx.user_query or "").lower()
        if ctx.electrical_conductivity_ds_m is not None:
            ec = ctx.electrical_conductivity_ds_m
            if crop_id == "chickpea":
                if ec >= 1.0:
                    res.warnings.append(
                        f"Reported Soil Electrical Conductivity is {ec} dS/m. "
                        "ICRISAT 2010 (p. 8) states that saline soils and fields with a high water table are not suitable for chickpea. "
                        "Chickpea is salt-sensitive; soil salinity impairs germination, nodulation, and pod yield. "
                        "Detailed soil testing, water table depth verification, and drainage inspection are required before planting."
                    )
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_CHICKPEA_SALINITY_RISK",
                        domain="Soil Intelligence",
                        parameter_checked="electrical_conductivity_ds_m",
                        rule_statement="Elevated soil EC represents salinity risk for chickpea (ICRISAT 2010, p. 8)",
                        condition_met=False if ec >= 2.0 else True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icrisat_chickpea_2010",
                        document_title="Chickpea Seed Production Manual",
                        section_or_pages="p. 8",
                        supporting_statement="Saline soil and fields with a high water table are not suitable for chickpea.",
                        applicability_conditions="electrical_conductivity_ds_m >= 1.0",
                        enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                        can_trigger_disqualification=False
                    ))
                else:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id="RULE_CHICKPEA_SALINITY_NON_SALINE",
                        domain="Soil Intelligence",
                        parameter_checked="electrical_conductivity_ds_m",
                        rule_statement=f"Soil EC {ec} dS/m is non-saline (< 1.0 dS/m) for chickpea",
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id="icrisat_chickpea_2010",
                        document_title="Chickpea Seed Production Manual",
                        section_or_pages="p. 8",
                        supporting_statement="Non-saline soil meets chickpea salinity tolerance.",
                        applicability_conditions="electrical_conductivity_ds_m < 1.0",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
            else:
                max_ec = _extract_ec_threshold(soil_req.salinity_sensitivity)
                if max_ec is None:
                    res.unsupported_parameters.append("soil_ec_numeric_threshold")
                elif ec > max_ec:
                    msg = (
                        f"Soil EC ({ec} dS/m) exceeds documented threshold ({max_ec} dS/m) for {profile.common_name}: "
                        f"{soil_req.salinity_sensitivity}."
                    )
                    res.warnings.append(msg)
                    res.limiting_factors.append(msg)
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_SALINITY_{crop_id.upper()}",
                        domain="Soil Intelligence",
                        parameter_checked="electrical_conductivity_ds_m",
                        rule_statement=msg,
                        condition_met=False,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=soil_req.salinity_sensitivity,
                        applicability_conditions=f"electrical_conductivity_ds_m > {max_ec}",
                        enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                        can_trigger_disqualification=False
                    ))
                else:
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_SALINITY_{crop_id.upper()}",
                        domain="Soil Intelligence",
                        parameter_checked="electrical_conductivity_ds_m",
                        rule_statement=f"Soil EC ({ec} dS/m) is within tolerance (<= {max_ec} dS/m) for {profile.common_name}",
                        condition_met=True,
                        evidence_tier=tier,
                        citation=citation,
                        claim_verification_status="VERIFIED" if tier == EvidenceTier.VERIFIED else "CONDITIONAL",
                        source_id=soil_src_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=soil_req.salinity_sensitivity,
                        applicability_conditions=f"electrical_conductivity_ds_m <= {max_ec}",
                        enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                        can_trigger_disqualification=False
                    ))
        else:
            is_canal = (ctx.irrigation_source == "canal") or ("canal" in q_lower)
            is_well = (ctx.irrigation_source in ("well", "borewell")) or ("well" in q_lower)
            if is_canal or is_well:
                res.missing_parameters.append("electrical_conductivity_ds_m")
                if is_well and ("untested" in q_lower or "haven't tested" in q_lower or "not tested" in q_lower):
                    res.warnings.append(
                        "Soil and water EC testing is essential before continuous groundwater irrigation "
                        "to monitor secondary soil salinization and sodicity."
                    )

        # -------------------------------------------------------------
        # 6. Nutrient Status (Available N & SOC)
        # Claims from mpkv_pop_2023 are CONDITIONALLY_SUPPORTED / ADVISORY_ONLY
        # -------------------------------------------------------------
        if ctx.available_nitrogen_kg_ha is not None:
            avail_n = ctx.available_nitrogen_kg_ha
            if avail_n < 280.0:
                res.warnings.append(
                    f"Available Nitrogen is Low ({avail_n} kg/ha < 280 kg/ha standard in regional practice). Basal and split nitrogen fertilizer is advised."
                )
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_AVAILABLE_NITROGEN_DEFICIENCY",
                    domain="Soil Fertility Intelligence",
                    parameter_checked="available_nitrogen_kg_ha",
                    rule_statement="Available N < 280 kg/ha is Low; requires external nitrogen application (MPKV PoP)",
                    condition_met=True,
                    evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                    citation=citation,
                    claim_verification_status="CONDITIONALLY_SUPPORTED",
                    source_id="mpkv_pop_2023",
                    document_title="Package of Practices for Field Crops of Western Maharashtra",
                    section_or_pages="Compendium requires physical inspection",
                    supporting_statement="Available N < 280 kg/ha indicates low fertility status in regional soil testing standards.",
                    applicability_conditions="available_nitrogen_kg_ha < 280.0",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))

        if ctx.soil_organic_carbon_pct is not None:
            soc = ctx.soil_organic_carbon_pct
            if soc < 0.50:
                res.warnings.append(
                    f"Soil Organic Carbon is Low ({soc}% < 0.50% threshold for Maharashtra Vertisols). Incorporate 5–10 t/ha FYM or compost."
                )
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id="RULE_SOIL_ORGANIC_CARBON_LOW",
                    domain="Soil Fertility Intelligence",
                    parameter_checked="soil_organic_carbon_pct",
                    rule_statement="SOC < 0.50% indicates low soil organic carbon in Maharashtra soils (MPKV PoP)",
                    condition_met=True,
                    evidence_tier=EvidenceTier.CONDITIONALLY_SUPPORTED,
                    citation=citation,
                    claim_verification_status="CONDITIONALLY_SUPPORTED",
                    source_id="mpkv_pop_2023",
                    document_title="Package of Practices for Field Crops of Western Maharashtra",
                    section_or_pages="Compendium requires physical inspection",
                    supporting_statement="SOC < 0.50% represents low organic carbon in semi-arid Vertisols.",
                    applicability_conditions="soil_organic_carbon_pct < 0.50",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))

        return res
