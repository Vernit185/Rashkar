"""Official institutional agronomic source registry, allowlist, Vidarbha geography, and licence gates."""

from __future__ import annotations

from typing import Any, Dict, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.core.config import settings
from cropnet.services.api.app.models.data_foundation import DataSourceRegistryModel

PRIORITY_CROP_COHORT: Tuple[str, ...] = (
    "soybean",
    "pigeon_pea",
    "cotton",
    "rice",
    "maize",
    "sorghum",
    "chickpea",
    "safflower",
)

VIDARBHA_DISTRICTS: Tuple[str, ...] = (
    "Bhandara",
    "Chandrapur",
    "Gondia",
    "Gadchiroli",
    "Nagpur",
    "Amravati",
    "Akola",
    "Yavatmal",
    "Buldhana",
    "Wardha",
    "Washim",
)

# Source-defined institutional regions must remain distinct from VRL/VRN/GH/TR1/TR2/SC/AR/MR/HRM
SOURCE_DEFINED_REGIONS: Tuple[str, ...] = (
    "Vidarbha",
    "Marathwada",
    "Konkan",
    "Western Maharashtra",
    "MPKV Research Jurisdiction",
    "ICAR / CVRC Zone",
)

ALLOWED_INSTITUTIONAL_DOMAINS: Tuple[str, ...] = (
    "mpkv.ac.in",
    "www.mpkv.ac.in",
    "vnmkv.ac.in",
    "www.vnmkv.ac.in",
    "icar.gov.in",
    "www.icar.gov.in",
    "pdkv.ac.in",
    "www.pdkv.ac.in",
    "dbskkv.org",
    "www.dbskkv.org",
)

OFFICIAL_EVIDENCE_SOURCES: Tuple[Dict[str, Any], ...] = (
    {
        "source_key": "mpkv_research_tech_recomm",
        "source_name": "MPKV Research Technology Recommendations",
        "publisher": "Mahatma Phule Krishi Vidyapeeth (MPKV), Rahuri",
        "source_category": "university_advisory",
        "institution_type": "sau_mpkv",
        "source_url": "https://mpkv.ac.in/Research/ResearchTechRecomm",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "Western Maharashtra (MPKV research jurisdiction — distinct from 9 application ACZs)",
        "temporal_resolution": "Institutional Research Compendium (Requires source year verification)",
        "spatial_resolution": "Source-defined MPKV Research Region",
        "licence_name": "Institutional University Publication (Permission Pending Verification)",
        "attribution_requirement": "Mahatma Phule Krishi Vidyapeeth (MPKV), Rahuri",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "notes": "Official MPKV research technology recommendations page; keep content non-operational until explicit permission verification.",
    },
    {
        "source_key": "vnmkv_profile_2026",
        "source_name": "VNMKV Profile 2026",
        "publisher": "Vasantrao Naik Marathwada Krishi Vidyapeeth (VNMKV), Parbhani",
        "source_category": "university_advisory",
        "institution_type": "sau_vnmkv",
        "source_url": "https://vnmkv.ac.in/static/documents/quicklinks/VNMKV_Profile_2026.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2026,
        "geographic_coverage": "Marathwada Region (VNMKV jurisdiction — distinct from 9 application ACZs)",
        "temporal_resolution": "2026 Institutional Profile",
        "spatial_resolution": "Source-defined Marathwada Region",
        "licence_name": "Institutional University Publication (Permission Pending Verification)",
        "attribution_requirement": "Vasantrao Naik Marathwada Krishi Vidyapeeth (VNMKV), Parbhani",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "notes": "Official VNMKV 2026 PDF; permission verification required before operational approval.",
    },
    {
        "source_key": "icar_kharif_agro_advisories_2025",
        "source_name": "ICAR Kharif Agro-Advisories for Farmers 2025",
        "publisher": "Indian Council of Agricultural Research (ICAR)",
        "source_category": "icar_publication",
        "institution_type": "icar",
        "source_url": "https://icar.gov.in/sites/default/files/Circulars/ICAR%20En-Kharif%20Agro-Advisories%20for%20Farmers%202025.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2025,
        "geographic_coverage": "Maharashtra (Explicitly includes Vidarbha 11 districts where stated; never statewide by assumption)",
        "temporal_resolution": "Archived Kharif 2025 Seasonal Advisory (Not automatically valid for Kharif 2026+)",
        "spatial_resolution": "District / Source-defined Region",
        "licence_name": "ICAR Non-Commercial Farmer Advisory Sharing Permission (Attribution Required)",
        "attribution_requirement": "Indian Council of Agricultural Research (ICAR) — Non-Commercial Sharing with Attribution",
        "redistribution_allowed": False,
        "licence_status": "non_commercial_restricted",
        "access_status": "available",
        "permitted_usage": "non_commercial_advisory_with_attribution",
        "ingestion_status": "registered",
        "notes": "Preserves ICAR non-commercial sharing & attribution terms; blocked automatically in commercial deployments; treated as archived Kharif 2025 evidence.",
    },
    {
        "source_key": "pdkv_yavatmal_research_activities",
        "source_name": "PDKV Yavatmal Research Activities",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/?page_id=4040",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "Yavatmal / Vidarbha (PDKV research jurisdiction — distinct from 9 application ACZs)",
        "temporal_resolution": "Institutional Research Activity Page",
        "spatial_resolution": "District / Source-defined PDKV Station",
        "licence_name": "Institutional University Publication (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "notes": "Publicly accessible webpage; reuse permissions unconfirmed and held as permission_pending.",
    },
    {
        "source_key": "pdkv_extension_publications",
        "source_name": "PDKV Agricultural Extension Publications",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/?page_id=2499",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "Vidarbha Region (PDKV extension jurisdiction — distinct from 9 application ACZs)",
        "temporal_resolution": "Institutional Extension Catalogue",
        "spatial_resolution": "Source-defined Vidarbha Region",
        "licence_name": "Institutional University Publication (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "notes": "Publicly accessible webpage; reuse permissions unconfirmed and held as permission_pending.",
    },
    {
        "source_key": "dbskkv_joint_agresco_2021",
        "source_name": "DBSKKV Joint AGRESCO 2021 English Recommendations",
        "publisher": "Dr. Balasaheb Sawant Konkan Krishi Vidyapeeth (DBSKKV), Dapoli",
        "source_category": "university_advisory",
        "institution_type": "sau_bskkv",
        "source_url": "https://www.dbskkv.org/assets/pdf/recommendations/Joint%20Agresco-2021%20English%20Recommendations%20New%20Final.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2021,
        "geographic_coverage": "Konkan Region (DBSKKV jurisdiction — distinct from 9 application ACZs)",
        "temporal_resolution": "Historical 2021 Joint AGRESCO Edition (Requires current confirmation)",
        "spatial_resolution": "Source-defined Konkan Region",
        "licence_name": "Institutional University Publication (Permission Pending Verification)",
        "attribution_requirement": "Dr. Balasaheb Sawant Konkan Krishi Vidyapeeth (DBSKKV), Dapoli",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "notes": "Historical 2021 AGRESCO recommendations; permission verification and current confirmation required.",
    },
    {
        "source_key": "vnmkv_recommended_technologies_2020",
        "source_name": "VNMKV Recommended Technologies 2020",
        "publisher": "Vasantrao Naik Marathwada Krishi Vidyapeeth (VNMKV), Parbhani",
        "source_category": "university_advisory",
        "institution_type": "sau_vnmkv",
        "source_url": "https://vnmkv.ac.in/static/documents/home_research/ResearchRecommendation/Recommended-Technologies_2020.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2020,
        "geographic_coverage": "Marathwada Region (VNMKV jurisdiction — distinct from 9 application ACZs)",
        "temporal_resolution": "Historical 2020 Technologies Edition (Requires current confirmation)",
        "spatial_resolution": "Source-defined Marathwada Region",
        "licence_name": "Institutional University Publication (Permission Pending Verification)",
        "attribution_requirement": "Vasantrao Naik Marathwada Krishi Vidyapeeth (VNMKV), Parbhani",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "notes": "Historical 2020 PDF; permission verification and current confirmation required before operational promotion.",
    },
)


def seed_official_evidence_sources(db: Session) -> int:
    """Idempotently register all 7 official institutional sources with exact URLs and licence metadata."""
    created = 0
    existing_by_key = {
        row.source_key: row
        for row in db.query(DataSourceRegistryModel).all()
    }
    for spec in OFFICIAL_EVIDENCE_SOURCES:
        row = existing_by_key.get(spec["source_key"])
        if row is None:
            db.add(DataSourceRegistryModel(**spec))
            created += 1
        else:
            # Backfill Phase 5A metadata columns if null without overwriting admin licence decisions
            if not getattr(row, "source_type", None):
                row.source_type = spec["source_type"]
            if getattr(row, "publication_year", None) is None and spec["publication_year"] is not None:
                row.publication_year = spec["publication_year"]
            if not getattr(row, "permitted_usage", None):
                row.permitted_usage = spec["permitted_usage"]
            if not row.source_url:
                row.source_url = spec["source_url"]
    if created:
        db.commit()
    else:
        db.commit()
    return created


def check_source_licence_eligibility(
    source: DataSourceRegistryModel,
    *,
    deployment_usage_mode: str | None = None,
) -> Tuple[bool, str]:
    """Enforce source licence gates prior to activating operational evidence."""
    mode = (deployment_usage_mode or getattr(settings, "DEPLOYMENT_USAGE_MODE", "non_commercial_advisory")).strip().lower()
    l_status = (source.licence_status or "").strip().lower()

    if l_status == "verified_reusable":
        return True, "Source licence verified reusable."

    if l_status == "non_commercial_restricted":
        if mode == "commercial":
            return (
                False,
                f"Licence conflict: source '{source.source_key}' is non-commercial restricted and cannot be activated in a commercial deployment.",
            )
        if not (source.attribution_requirement or "").strip():
            return (
                False,
                f"Attribution requirement missing for non-commercial source '{source.source_key}'.",
            )
        return True, "Non-commercial sharing permitted with preserved institutional attribution."

    return (
        False,
        f"Source '{source.source_key}' has licence_status='{source.licence_status}'; operational approval is blocked until reuse permissions are verified.",
    )
