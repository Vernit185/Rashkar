"""
CropNet AI — Evidence Gate for Deterministic Agricultural Intelligence.

Classifies agricultural evidence into canonical tiers, ensures that unverified
or bibliographic sources do not trigger hard agronomic disqualifications,
and strictly prevents silent evidence upgrading.
"""
from typing import Optional, Dict, Any, Tuple
from cropnet.services.api.app.schemas.agriculture_intelligence import (
    EvidenceTier,
    CitationMetadata,
    EnforcementLevel
)


# Canonical mapping of registered Supabase source IDs to evidence tiers
SOURCE_TIER_MAPPING: Dict[str, EvidenceTier] = {
    # Tier 1: Verified Authoritative Literature (directly verified in repository)
    "mpkv_research_2023": EvidenceTier.VERIFIED,
    "icrisat_chickpea_2010": EvidenceTier.VERIFIED,
    "icar_nrcp_manage_2022": EvidenceTier.VERIFIED,
    
    # Tier 2: Conditionally Supported Institutional Bulletins / Pending Full Compendium
    "mpkv_pop_2023": EvidenceTier.CONDITIONALLY_SUPPORTED,
    "icar_cicr_cotton_2022": EvidenceTier.CONDITIONALLY_SUPPORTED,
    "icar_iiwbr_wheat_2022": EvidenceTier.CONDITIONALLY_SUPPORTED,
    "icar_iisr_soybean_2022": EvidenceTier.CONDITIONALLY_SUPPORTED,
    "icar_iimr_millets_2022": EvidenceTier.CONDITIONALLY_SUPPORTED,
    
    # Tier 3: Unverified Bibliographic / General Brochures
    "iisr_brochure_glance": EvidenceTier.UNVERIFIED_BIBLIOGRAPHIC,
    "icar_iisr_sugarcane_2022": EvidenceTier.UNVERIFIED_BIBLIOGRAPHIC,
    "icar_iipr_pulses_2022": EvidenceTier.UNVERIFIED_BIBLIOGRAPHIC,
    
    # Tier 4: Superseded Historical Manuals
    "icar_nrcp_pomegranate_2021": EvidenceTier.UNVERIFIED_BIBLIOGRAPHIC
}


class EvidenceGate:
    """
    Evaluates evidence quality before allowing a rule to disqualify a crop
    or prescribe numerical dosages.
    """

    @staticmethod
    def get_tier(source_id: Optional[str], evidence_status: Optional[str] = None) -> EvidenceTier:
        """
        Resolve canonical evidence tier for a source ID.
        Never promotes unverified or derived claims to Tier 1 VERIFIED status.
        """
        if not source_id:
            return EvidenceTier.UNSUPPORTED
        tier = SOURCE_TIER_MAPPING.get(source_id, EvidenceTier.UNSUPPORTED)
        if evidence_status:
            status_norm = evidence_status.strip().lower()
            if status_norm in ("unverified", "unverified_bibliographic", "superseded_by_2022_manual", "unsupported"):
                if tier == EvidenceTier.VERIFIED:
                    return EvidenceTier.CONDITIONALLY_SUPPORTED
                return EvidenceTier.UNVERIFIED_BIBLIOGRAPHIC if tier == EvidenceTier.CONDITIONALLY_SUPPORTED else tier
            if status_norm in ("requires_pop_compendium", "derived", "regional_screening", "requires_regional_validation"):
                if tier == EvidenceTier.VERIFIED:
                    # Module-level status clarifies derived/screening rather than verified hard claim
                    return EvidenceTier.CONDITIONALLY_SUPPORTED
        return tier

    @staticmethod
    def can_enforce_hard_disqualification(tier: EvidenceTier, enforcement_level: Optional[EnforcementLevel] = None) -> bool:
        """
        Only VERIFIED Tier 1 agricultural references (under explicit VERIFIED_HARD_CONSTRAINT
        enforcement level when supplied) may independently authorize hard agronomic exclusions.
        """
        if tier != EvidenceTier.VERIFIED:
            return False
        if enforcement_level is not None:
            return enforcement_level == EnforcementLevel.VERIFIED_HARD_CONSTRAINT
        return True

    @staticmethod
    def can_prescribe_numerical_dosages(tier: EvidenceTier) -> bool:
        """
        Only VERIFIED evidence can prescribe hard numerical thresholds or quantitative inputs.
        """
        return tier == EvidenceTier.VERIFIED

    @staticmethod
    def format_citation(
        source_id: str,
        organization: str,
        publication_title: str,
        publication_year: Optional[int] = None,
        section_or_pages: Optional[str] = None
    ) -> CitationMetadata:
        """Create structured citation metadata with explicit evidence tier."""
        tier = EvidenceGate.get_tier(source_id)
        return CitationMetadata(
            source_id=source_id,
            organization=organization,
            publication_title=publication_title,
            publication_year=publication_year,
            section_or_pages=section_or_pages,
            evidence_tier=tier
        )
