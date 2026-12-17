"""
CropNet AI — Deterministic Regional Suitability Evaluator.

Evaluates pilot taluka agroecological conditions, distinguishes regional
screening from farm verification, and enforces strict governance boundaries.
Phase 5.1.2: Separated governance classifications from scientific claims;
removed unsupported numerical thresholds (>2000 mm, >50% RH).
"""
from typing import List, Dict, Optional, Any
from cropnet.services.api.app.schemas.agriculture_intelligence import (
    FarmContextInput,
    DecisionState,
    AppliedRuleRecord,
    EvidenceTier,
    EnforcementLevel,
    CitationMetadata
)
from cropnet.services.api.app.schemas.crop import CropFullProfileResponse
from cropnet.services.api.app.services.agriculture_intelligence.evidence_gate import EvidenceGate


class RegionalEvaluationResult:
    def __init__(self, crop_id: str):
        self.crop_id = crop_id
        self.regional_decision_state: DecisionState = DecisionState.REQUIRES_REGIONAL_VALIDATION
        self.is_disqualified: bool = False
        self.disqualification_reasons: List[str] = []
        self.has_regional_evidence: bool = False
        self.regional_evidence_tier: EvidenceTier = EvidenceTier.UNSUPPORTED
        self.limiting_factors: List[str] = []
        self.warnings: List[str] = []
        self.applied_rules: List[AppliedRuleRecord] = []
        self.citation: Optional[CitationMetadata] = None


class RegionalSuitabilityEvaluator:
    """
    Evaluates regional suitability classifications deterministically from
    actual crop regional records without inventing regional characteristics
    or hardcoding a 4-taluka boundary.
    """

    @staticmethod
    def _resolve_regional_record(
        ctx: FarmContextInput,
        profile: CropFullProfileResponse,
        regional_record: Optional[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        if regional_record is not None:
            return regional_record
        if not ctx.taluka or not profile.regional_suitability:
            return None
        clean_taluka = ctx.taluka.strip().lower()
        clean_district = ctx.district.strip().lower() if ctx.district else None
        for r in profile.regional_suitability:
            if r.taluka.strip().lower() == clean_taluka:
                if clean_district and r.district and r.district.strip().lower() != clean_district:
                    continue
                return {
                    "taluka": r.taluka,
                    "district": r.district,
                    "suitability_status": r.suitability_status,
                    "agronomic_rationale": r.agronomic_rationale,
                    "limiting_factors": list(r.limiting_factors or []),
                    "evidence_status": r.evidence_status,
                    "source_id": r.source_id,
                }
        return None

    @staticmethod
    def evaluate(
        ctx: FarmContextInput,
        profile: CropFullProfileResponse,
        regional_record: Optional[Dict[str, Any]] = None,
        citation: Optional[CitationMetadata] = None
    ) -> RegionalEvaluationResult:
        res = RegionalEvaluationResult(crop_id=profile.id)
        res.citation = citation
        crop_id = profile.id
        record = RegionalSuitabilityEvaluator._resolve_regional_record(ctx, profile, regional_record)

        # -------------------------------------------------------------
        # 1. Record-Driven Regional Suitability Evaluation
        # -------------------------------------------------------------
        if record is not None:
            res.has_regional_evidence = True
            rec_taluka = record.get("taluka") or ctx.taluka or "unspecified"
            rec_district = record.get("district") or ctx.district
            loc_label = f"{rec_taluka} ({rec_district})" if rec_district else rec_taluka
            status_text = (record.get("suitability_status") or "").strip()
            status_lower = status_text.lower()
            ev_status = (record.get("evidence_status") or "").strip().lower()
            rationale = (record.get("agronomic_rationale") or "").strip()
            limiting = list(record.get("limiting_factors") or [])
            source_id = record.get("source_id")

            # Raw source tier checks whether source itself is Tier 1 VERIFIED
            raw_source_tier = EvidenceGate.get_tier(source_id)
            res.regional_evidence_tier = raw_source_tier

            for lf in limiting:
                if lf and lf not in res.limiting_factors:
                    res.limiting_factors.append(lf)

            if rationale:
                res.warnings.append(rationale)

            if "unsuitable" in status_lower:
                if ev_status == "verified_authoritative" and EvidenceGate.can_enforce_hard_disqualification(
                    raw_source_tier, EnforcementLevel.VERIFIED_HARD_CONSTRAINT
                ):
                    res.regional_decision_state = DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT
                    res.is_disqualified = True
                    msg = (
                        f"Regional Exclusion ({loc_label}): {profile.common_name} is marked '{status_text}'. "
                        f"{rationale}"
                    ).strip()
                    res.disqualification_reasons.append(msg)
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_REGIONAL_RECORD_EXCLUSION_{crop_id.upper()}",
                        domain="Crop Suitability",
                        parameter_checked="taluka",
                        rule_statement=msg,
                        condition_met=False,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status="VERIFIED",
                        source_id=source_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=rationale or status_text,
                        applicability_conditions=f"taluka == '{rec_taluka}'",
                        enforcement_level=EnforcementLevel.VERIFIED_HARD_CONSTRAINT,
                        can_trigger_disqualification=True
                    ))
                else:
                    # Regional record marks unsuitable/high disease risk under regional validation or non-Tier-1 source
                    res.regional_decision_state = DecisionState.REQUIRES_REGIONAL_VALIDATION
                    res.applied_rules.append(AppliedRuleRecord(
                        rule_id=f"RULE_REGIONAL_VALIDATION_{crop_id.upper()}",
                        domain="Crop Suitability",
                        parameter_checked="taluka",
                        rule_statement=(
                            f"{profile.common_name} in {loc_label} is classified '{status_text}' ({ev_status or 'unverified'}) "
                            "and requires localized regional validation."
                        ),
                        condition_met=True,
                        evidence_tier=raw_source_tier,
                        citation=citation,
                        claim_verification_status=(
                            "CONDITIONAL" if raw_source_tier in (EvidenceTier.VERIFIED, EvidenceTier.CONDITIONALLY_SUPPORTED) else "UNVERIFIED"
                        ),
                        source_id=source_id,
                        document_title=citation.publication_title if citation else None,
                        section_or_pages=citation.section_or_pages if citation else None,
                        supporting_statement=rationale or status_text,
                        applicability_conditions=f"taluka == '{rec_taluka}'",
                        enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                        can_trigger_disqualification=False
                    ))

            elif ev_status == "verified_authoritative" and raw_source_tier == EvidenceTier.VERIFIED:
                res.regional_decision_state = DecisionState.VERIFIED_SUITABLE
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_REGIONAL_VERIFIED_{crop_id.upper()}",
                    domain="Crop Suitability",
                    parameter_checked="taluka",
                    rule_statement=f"{profile.common_name} in {loc_label}: {status_text} (Verified regional record)",
                    condition_met=True,
                    evidence_tier=raw_source_tier,
                    citation=citation,
                    claim_verification_status="VERIFIED",
                    source_id=source_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=rationale or status_text,
                    applicability_conditions=f"taluka == '{rec_taluka}'",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))

            elif ev_status == "regional_screening":
                res.regional_decision_state = DecisionState.REGIONAL_SCREENING_ONLY
                res.warnings.append(
                    f"Regional screening baseline for {loc_label} ({status_text}) does NOT substitute for plot-level "
                    "soil depth, salinity, and drainage verification."
                )
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_REGIONAL_SCREENING_{crop_id.upper()}",
                    domain="Crop Suitability",
                    parameter_checked="taluka",
                    rule_statement=f"{profile.common_name} in {loc_label}: {status_text} (Regional screening level)",
                    condition_met=True,
                    evidence_tier=raw_source_tier,
                    citation=citation,
                    claim_verification_status=(
                        "VERIFIED" if raw_source_tier == EvidenceTier.VERIFIED else "CONDITIONAL"
                    ),
                    source_id=source_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=rationale or status_text,
                    applicability_conditions=f"taluka == '{rec_taluka}'",
                    enforcement_level=EnforcementLevel.ADVISORY_ONLY,
                    can_trigger_disqualification=False
                ))

            else:
                # requires_regional_validation or any other non-verified status
                res.regional_decision_state = DecisionState.REQUIRES_REGIONAL_VALIDATION
                res.applied_rules.append(AppliedRuleRecord(
                    rule_id=f"RULE_REGIONAL_VALIDATION_{crop_id.upper()}",
                    domain="Crop Suitability",
                    parameter_checked="taluka",
                    rule_statement=f"{profile.common_name} in {loc_label}: {status_text} (Requires regional validation)",
                    condition_met=True,
                    evidence_tier=raw_source_tier,
                    citation=citation,
                    claim_verification_status=(
                        "CONDITIONAL" if raw_source_tier in (EvidenceTier.VERIFIED, EvidenceTier.CONDITIONALLY_SUPPORTED) else "UNVERIFIED"
                    ),
                    source_id=source_id,
                    document_title=citation.publication_title if citation else None,
                    section_or_pages=citation.section_or_pages if citation else None,
                    supporting_statement=rationale or status_text,
                    applicability_conditions=f"taluka == '{rec_taluka}'",
                    enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
                    can_trigger_disqualification=False
                ))

            # Optional record-driven caveat if record rationale itself mentions Vertisols/shallow exclusion
            if (
                ctx.soil_texture
                and "vertisol" in rationale.lower()
                and any(k in ctx.soil_texture.lower() for k in ("gravel", "shallow", "laterite"))
            ):
                res.limiting_factors.append(
                    f"Texture caveat: {profile.common_name} regional record references Vertisols, which may not apply to '{ctx.soil_texture}' soil."
                )

            return res

        # -------------------------------------------------------------
        # 2. Missing Regional Evidence — Explicit Uncertainty
        # -------------------------------------------------------------
        res.has_regional_evidence = False
        res.regional_evidence_tier = EvidenceTier.UNSUPPORTED
        res.regional_decision_state = DecisionState.REQUIRES_REGIONAL_VALIDATION

        if ctx.taluka and ctx.taluka.strip():
            taluka_display = ctx.taluka.strip()
            loc_str = f"{taluka_display} ({ctx.district.strip()})" if ctx.district and ctx.district.strip() else taluka_display
            msg = (
                f"No verified regional suitability record is available for {profile.common_name} in '{loc_str}'. "
                "Local agro-climatic and trial validation is required before relying on this crop recommendation."
            )
            limiting_msg = f"Unverified regional coverage for '{loc_str}'; localized agro-climatic validation required."
        else:
            msg = (
                f"Farm taluka/location is unspecified; regional suitability for {profile.common_name} "
                "cannot be verified without location details."
            )
            limiting_msg = "Location/taluka unspecified; regional suitability validation required."

        res.warnings.append(msg)
        res.limiting_factors.append(limiting_msg)
        res.applied_rules.append(AppliedRuleRecord(
            rule_id="RULE_REGIONAL_RECORD_UNAVAILABLE",
            domain="Crop Suitability",
            parameter_checked="taluka",
            rule_statement=msg,
            condition_met=False,
            evidence_tier=EvidenceTier.UNSUPPORTED,
            citation=None,
            claim_verification_status="UNVERIFIED",
            source_id=None,
            document_title=None,
            section_or_pages=None,
            supporting_statement="No verified regional suitability record exists for the requested location.",
            applicability_conditions=f"taluka == '{ctx.taluka or ''}'",
            enforcement_level=EnforcementLevel.CONDITIONAL_CONSTRAINT,
            can_trigger_disqualification=False
        ))

        return res
