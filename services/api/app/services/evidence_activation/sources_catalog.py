"""Official institutional agronomic source registry, allowlist, Vidarbha geography, and licence gates."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.core.config import settings
from cropnet.services.api.app.models.data_foundation import (
    RIGHTS_STATUS_VALUES,
    DataSourceRegistryModel,
)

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

VIDARBHA_BATCH1_PRIORITY_CROPS: Tuple[str, ...] = (
    "cotton",
    "soybean",
    "pigeon_pea",
    "sorghum",
    "chickpea",
    "rice",
)

VIDARBHA_DISTRICTS: Tuple[str, ...] = (
    "Buldana",
    "Akola",
    "Washim",
    "Amravati",
    "Yavatmal",
    "Wardha",
    "Nagpur",
    "Bhandara",
    "Gondia",
    "Chandrapur",
    "Gadchiroli",
)

PDKV_SOURCE_ZONES: Tuple[str, ...] = (
    "Assured Rainfall Kharif Crop Zone",
    "Assured Rainfall Zone",
    "Moderate Rainfall Zone",
    "High Rainfall Zone",
)

# Source-defined institutional regions must remain distinct from VRL/VRN/GH/TR1/TR2/SC/AR/MR/HRM
SOURCE_DEFINED_REGIONS: Tuple[str, ...] = (
    "Vidarbha",
    "Marathwada",
    "Konkan",
    "Western Maharashtra",
    "MPKV Research Jurisdiction",
    "ICAR / CVRC Zone",
) + PDKV_SOURCE_ZONES

ALLOWED_INSTITUTIONAL_DOMAINS: Tuple[str, ...] = (
    "mpkv.ac.in",
    "www.mpkv.ac.in",
    "vnmkv.ac.in",
    "www.vnmkv.ac.in",
    "icar.gov.in",
    "www.icar.gov.in",
    "icar-crida.res.in",
    "www.icar-crida.res.in",
    "pdkv.ac.in",
    "www.pdkv.ac.in",
    "dbskkv.org",
    "www.dbskkv.org",
    "oar.icrisat.org",
    "agris.fao.org",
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
        "language_code": "en",
        "notes": "Historical 2020 PDF; permission verification and current confirmation required before operational promotion.",
    },
    # ── Phase 5B Vidarbha Batch 1 Official PDKV & ICAR-CRIDA Sources ──────────
    {
        "source_key": "pdkv_research_recommendations_index",
        "source_name": "PDKV Research Accomplishments and Recommendations Index",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/?page_id=124",
        "source_type": "webpage",
        "publication_year": 2026,
        "geographic_coverage": "Vidarbha Region (PDKV Research Accomplishments & Joint AGRESCO Index)",
        "temporal_resolution": "Multi-Year AGRESCO Index (2012–2026)",
        "spatial_resolution": "Source-defined Vidarbha Zones",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
        "notes": "Links Joint AGRESCO 2026 Marathi PDF (English 2026 unlinked/unavailable), 2025 EN/MR, and 2024 EN/MR.",
    },
    {
        "source_key": "pdkv_cotton_research_recommendations",
        "source_name": "PDKV Cotton Research Recommendations (AICRP on Cotton, Akola)",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/?page_id=4387",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "Akola / Vidarbha (AICRP on Cotton, Akola — distinct from 9 application ACZs)",
        "temporal_resolution": "Station Webpage (Publication year unconfirmed)",
        "spatial_resolution": "Research Station / Source-defined Vidarbha",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    {
        "source_key": "pdkv_pigeonpea_research_recommendations",
        "source_name": "PDKV Pigeonpea Research Recommendations (AICRP on Pigeonpea, Akola)",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/?page_id=4508",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "Akola / Vidarbha (AICRP on Pigeonpea, Akola — distinct from 9 application ACZs)",
        "temporal_resolution": "Station Webpage (Publication year unconfirmed)",
        "spatial_resolution": "Research Station / Source-defined Vidarbha",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    {
        "source_key": "pdkv_amravati_regional_research_centre",
        "source_name": "PDKV Regional Research Centre, Amravati",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/?page_id=4051",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "Amravati RRC Station / Assured Rainfall Zone (Preserve station scope)",
        "temporal_resolution": "Station Webpage (Publication year unconfirmed)",
        "spatial_resolution": "Research Station / District",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    {
        "source_key": "pdkv_aicrp_soybean_amravati",
        "source_name": "PDKV AICRP Soybean, Amravati",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/?page_id=4584",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "Amravati / Vidarbha Soybean Station (Preserve station scope)",
        "temporal_resolution": "Station Webpage (Publication year unconfirmed)",
        "spatial_resolution": "Research Station / District",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    {
        "source_key": "pdkv_joint_agresco_2024_en",
        "source_name": "PDKV Joint AGRESCO 2024 English Recommendations",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/Circulars/Recom-2024English.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2024,
        "geographic_coverage": "Vidarbha Region (Assured/Moderate/High Rainfall Zones — distinct from 9 application ACZs)",
        "temporal_resolution": "2024 Joint AGRESCO Edition (Historical unless continued applicability confirmed)",
        "spatial_resolution": "Source-defined Vidarbha Zones / Districts",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    {
        "source_key": "pdkv_joint_agresco_2024_mr",
        "source_name": "PDKV Joint AGRESCO 2024 Marathi Recommendations",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/Circulars/Recom-2024Marathi.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2024,
        "geographic_coverage": "Vidarbha Region (Marathi Edition — kept separate from English)",
        "temporal_resolution": "2024 Joint AGRESCO Marathi Edition (Historical unless continued applicability confirmed)",
        "spatial_resolution": "Source-defined Vidarbha Zones / Districts",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "mr",
    },
    {
        "source_key": "pdkv_joint_agresco_2025_en",
        "source_name": "PDKV Joint AGRESCO 2025 English Recommendations",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/Circulars/Recom-2025English.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2025,
        "geographic_coverage": "Vidarbha Region (Assured/Moderate/High Rainfall Zones — distinct from 9 application ACZs)",
        "temporal_resolution": "2025 Joint AGRESCO Edition (Historical/Archived unless confirmed current)",
        "spatial_resolution": "Source-defined Vidarbha Zones / Districts",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    {
        "source_key": "pdkv_joint_agresco_2025_mr",
        "source_name": "PDKV Joint AGRESCO 2025 Marathi Recommendations",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/Circulars/Recom-2025Marathi.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2025,
        "geographic_coverage": "Vidarbha Region (Marathi Edition — kept separate from English)",
        "temporal_resolution": "2025 Joint AGRESCO Marathi Edition",
        "spatial_resolution": "Source-defined Vidarbha Zones / Districts",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "mr",
    },
    {
        "source_key": "pdkv_joint_agresco_2026_mr",
        "source_name": "PDKV Joint AGRESCO 2026 Marathi Recommendations",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/Circulars/Recom-2026Marathi.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2026,
        "geographic_coverage": "Vidarbha Region (Marathi Edition only; English 2026 unlinked/unavailable on PDKV index)",
        "temporal_resolution": "2026 Joint AGRESCO Marathi Edition",
        "spatial_resolution": "Source-defined Vidarbha Zones / Districts",
        "licence_name": "Copyright © Dr. PDKV Akola. All rights reserved (Permission Pending Verification)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "access_pending",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "mr",
    },
    {
        "source_key": "icar_crida_maharashtra_contingency_catalogue",
        "source_name": "ICAR-CRIDA Crop Contingency Plan Catalogue (Maharashtra)",
        "publisher": "ICAR - Central Research Institute for Dryland Agriculture (CRIDA), Hyderabad",
        "source_category": "icar_publication",
        "institution_type": "icar_crida",
        "source_url": "https://www.icar-crida.res.in/Crop_Contingency_Plan.html",
        "source_type": "webpage",
        "publication_year": None,
        "geographic_coverage": "India / Maharashtra District Contingency Catalogue (Strictly contingency strategies, not baseline crop suitability)",
        "temporal_resolution": "Catalogue Index (Mixed district contingency years)",
        "spatial_resolution": "District / Farming Situation",
        "licence_name": "ICAR Institutional Contingency Publication (Permission Pending Verification)",
        "attribution_requirement": "ICAR-CRIDA / PDKV Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "unavailable",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
        "notes": "Requires strict HTTPS TLS verification; currently blocked on live host by expired server TLS certificate.",
    },
    {
        "source_key": "icar_crida_nagpur_contingency_plan",
        "source_name": "ICAR-CRIDA / PDKV District Agriculture Contingency Plan — Nagpur",
        "publisher": "ICAR-CRIDA & Dr. PDKV, Akola",
        "source_category": "icar_publication",
        "institution_type": "icar_crida",
        "source_url": "https://www.icar-crida.res.in/CP/Maharastra/PDKV%2C%20Akola/Nagpur.pdf",
        "source_type": "pdf_publication",
        "publication_year": None,
        "geographic_coverage": "Nagpur District (Contingency Plan — delayed monsoon/drought/waterlogging only)",
        "temporal_resolution": "Contingency Plan Document (Verify effective year on document)",
        "spatial_resolution": "District / Farming Situation",
        "licence_name": "ICAR / PDKV Institutional Publication (Permission Pending Verification)",
        "attribution_requirement": "ICAR-CRIDA & Dr. PDKV, Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "unavailable",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    {
        "source_key": "icar_crida_amravati_contingency_plan",
        "source_name": "ICAR-CRIDA / PDKV District Agriculture Contingency Plan — Amravati",
        "publisher": "ICAR-CRIDA & Dr. PDKV, Akola",
        "source_category": "icar_publication",
        "institution_type": "icar_crida",
        "source_url": "https://www.icar-crida.res.in/CP/Maharastra/PDKV%2C%20Akola/Amravati.pdf",
        "source_type": "pdf_publication",
        "publication_year": None,
        "geographic_coverage": "Amravati District (Contingency Plan — delayed monsoon/drought/waterlogging only)",
        "temporal_resolution": "Contingency Plan Document (Verify effective year on document)",
        "spatial_resolution": "District / Farming Situation",
        "licence_name": "ICAR / PDKV Institutional Publication (Permission Pending Verification)",
        "attribution_requirement": "ICAR-CRIDA & Dr. PDKV, Akola",
        "redistribution_allowed": False,
        "licence_status": "permission_pending",
        "access_status": "unavailable",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
    },
    # ── Phase 5C Current Institutional Sources (ICAR-CRIDA non-www & ICRISAT 2026) ──
    {
        "source_key": "icar_crida_ccp_portal",
        "source_name": "ICAR-CRIDA Crop Contingency Plan Portal (ccp.html)",
        "publisher": "ICAR - Central Research Institute for Dryland Agriculture (CRIDA), Hyderabad",
        "source_category": "icar_publication",
        "institution_type": "icar_crida",
        "source_url": "https://icar-crida.res.in/ccp.html",
        "source_type": "webpage",
        "publication_year": 2026,
        "geographic_coverage": "Maharashtra / All 11 Vidarbha Districts Contingency Portal (Strictly contingency strategies, not baseline suitability)",
        "temporal_resolution": "Dynamic District Contingency Portal",
        "spatial_resolution": "District / Farming Situation",
        "licence_name": "ICAR-CRIDA Portal Terms (Permission Pending Verification)",
        "rights_holder": "ICAR - Central Research Institute for Dryland Agriculture (CRIDA), Hyderabad",
        "attribution_requirement": "ICAR-CRIDA, Hyderabad / Concerned SAU (PDKV Akola for Vidarbha)",
        "attribution_requirements": "ICAR-CRIDA, Hyderabad / Concerned SAU (PDKV Akola for Vidarbha)",
        "redistribution_allowed": False,
        "commercial_use_allowed": False,
        "licence_status": "permission_pending",
        "rights_status": "permission_pending",
        "access_status": "unavailable",
        "permitted_usage": "pending_rights_verification",
        "ingestion_status": "registered",
        "language_code": "en",
        "notes": "Current non-www ICAR-CRIDA contingency portal; strict HTTPS TLS verification fails on live host because server TLS certificate CN=www.icar-crida.res.in expired 2026-12-18T23:59:59Z.",
    },
    {
        "source_key": "icrisat_maharashtra_anticipatory_plan_2026",
        "source_name": "ICRISAT Anticipatory Action and Response Plan for Maharashtra (Kharif 2026)",
        "publisher": "ICRISAT, ICAR-CRIDA, ILRI, IITM, IMD (Working Paper, May 2026)",
        "source_category": "research_working_paper",
        "institution_type": "icrisat",
        "source_url": "https://oar.icrisat.org/13644/1/Anticipatory%20Action%20and%20Response%20Plan%20for%20Maharashtra.pdf",
        "source_type": "pdf_publication",
        "publication_year": 2026,
        "geographic_coverage": "Maharashtra State & Districts (Kharif 2026 El Niño Anticipatory Contingency Forecast; includes MH-5/6/7/8 ACZs & districts)",
        "temporal_resolution": "Kharif 2026 Seasonal Forecast (Published May 2026; Historical/Archived as of Dec 2026)",
        "spatial_resolution": "Maharashtra State / ACZ / District / Block Summary",
        "licence_name": "ICRISAT Copyright — Non-Commercial Sharing Permitted with Citation (OAR vs FAO AGRIS Licence Conflict Preserved)",
        "licence_identifier": "icrisat_noncommercial_with_citation",
        "licence_url": "https://oar.icrisat.org/13644/",
        "rights_holder": "International Crops Research Institute for the Semi-Arid Tropics (ICRISAT)",
        "permission_evidence": (
            "PDF Page 2: '© International Crops Research Institute for the Semi-Arid Tropics (ICRISAT), 2026. All rights reserved. "
            "ICRISAT holds the copyright to its publications, but these can be shared and duplicated for non-commercial purposes. "
            "Permission to make digital or hard copies of part(s) or all of any publication for non-commercial use is hereby granted as long as ICRISAT is properly cited. "
            "For any clarification, please contact the Director of Communication at info.comms@icrisat.org.' | "
            "FAO AGRIS URL: https://agris.fao.org/search/en/providers/122437/records/6a32c4e4b9a0a56f302a7112"
        ),
        "permitted_use": "Non-commercial sharing and duplication with attribution; supplementary contingency research context only (~80% AI-generated work in progress).",
        "commercial_use_allowed": False,
        "derivative_works_allowed": False,
        "excerpt_allowed": True,
        "attribution_requirement": "International Crops Research Institute for the Semi-Arid Tropics (ICRISAT), 2026 — Non-Commercial with Citation (info.comms@icrisat.org)",
        "attribution_requirements": "International Crops Research Institute for the Semi-Arid Tropics (ICRISAT), 2026 — Non-Commercial with Citation (info.comms@icrisat.org)",
        "redistribution_allowed": False,
        "licence_status": "non_commercial_restricted",
        "rights_status": "restricted_noncommercial",
        "access_status": "available",
        "permitted_usage": "non_commercial_internal_review_only",
        "rights_conflict_flag": True,
        "rights_conflict_notes": (
            "Metadata conflict preserved without inferring a permissive CC version: "
            "FAO AGRIS (https://agris.fao.org/search/en/providers/122437/records/6a32c4e4b9a0a56f302a7112) lists generic 'cc_attribution' without a CC version; "
            "ICRISAT OAR (https://oar.icrisat.org/13644/) reports \"['licenses_description_cc_attribution' not defined]\"; "
            "PDF Page 2 explicitly states 'All rights reserved... shared and duplicated for non-commercial purposes'. "
            "Requires verifiable rights clarification before operational reuse and remains non-commercial only."
        ),
        "third_party_materials_restricted": True,
        "third_party_materials_notes": (
            "Co-prepared with ICAR-CRIDA, ILRI, IITM, IMD and Maharashtra SAUs (MPKV, PDKV, VNMKV, DBSKKV); "
            "third-party climate figures, institutional logos, and tables remain subject to their respective owners."
        ),
        "ingestion_status": "registered",
        "language_code": "en",
        "notes": (
            "OAR record: https://oar.icrisat.org/13644/ | FAO AGRIS: https://agris.fao.org/search/en/providers/122437/records/6a32c4e4b9a0a56f302a7112 | "
            "Authors disclose report is a work in progress and approximately 80% generated using AI-based methods (iSAT); archived Kharif 2026 seasonal plan."
        ),
    },
)


_LEGACY_TO_RIGHTS = {
    "verified_reusable": "permission_granted",
    "non_commercial_restricted": "restricted_noncommercial",
    "permission_pending": "permission_pending",
    "access_pending": "unverified",
    "restricted": "permission_denied",
    "rejected": "permission_denied",
    "expired": "expired",
    "superseded": "superseded",
}

_RIGHTS_TO_LEGACY = {
    "unverified": "access_pending",
    "permission_pending": "permission_pending",
    "permission_granted": "verified_reusable",
    "restricted_noncommercial": "non_commercial_restricted",
    "permission_denied": "rejected",
    "expired": "restricted",
    "superseded": "restricted",
}


def normalize_rights_status(raw_status: Optional[str]) -> str:
    """Normalize either Phase 5C canonical or Phase 5A legacy licence states into Phase 5C rights states."""
    val = (raw_status or "unverified").strip().lower()
    if val in RIGHTS_STATUS_VALUES:
        return val
    return _LEGACY_TO_RIGHTS.get(val, "unverified")


def rights_to_legacy_licence_status(rights_status: str) -> str:
    """Map a Phase 5C rights status back to backward-compatible Phase 5A/2 licence_status."""
    norm = normalize_rights_status(rights_status)
    return _RIGHTS_TO_LEGACY.get(norm, "permission_pending")


def seed_official_evidence_sources(db: Session) -> int:
    """Idempotently register all official institutional sources with exact URLs and rights metadata."""
    created = 0
    existing_by_key = {
        row.source_key: row
        for row in db.query(DataSourceRegistryModel).all()
    }
    for spec in OFFICIAL_EVIDENCE_SOURCES:
        row = existing_by_key.get(spec["source_key"])
        if row is None:
            payload = dict(spec)
            payload.setdefault("rights_status", normalize_rights_status(payload.get("licence_status")))
            payload.setdefault("rights_holder", payload.get("publisher"))
            payload.setdefault("attribution_requirements", payload.get("attribution_requirement"))
            db.add(DataSourceRegistryModel(**payload))
            created += 1
        else:
            # Backfill missing metadata columns without overwriting existing admin decisions or historical candidates
            if not getattr(row, "source_type", None):
                row.source_type = spec["source_type"]
            if getattr(row, "publication_year", None) is None and spec["publication_year"] is not None:
                row.publication_year = spec["publication_year"]
            if not getattr(row, "permitted_usage", None):
                row.permitted_usage = spec["permitted_usage"]
            if not getattr(row, "language_code", None) and spec.get("language_code"):
                row.language_code = spec["language_code"]
            if not row.source_url:
                row.source_url = spec["source_url"]
            if not getattr(row, "rights_status", None) or row.rights_status == "unverified":
                row.rights_status = spec.get("rights_status") or normalize_rights_status(row.licence_status)
            if not getattr(row, "rights_holder", None):
                row.rights_holder = spec.get("rights_holder") or row.publisher
            if not getattr(row, "attribution_requirements", None):
                row.attribution_requirements = spec.get("attribution_requirements") or row.attribution_requirement
            if not getattr(row, "licence_url", None) and spec.get("licence_url"):
                row.licence_url = spec["licence_url"]
            if not getattr(row, "permission_evidence", None) and spec.get("permission_evidence"):
                row.permission_evidence = spec["permission_evidence"]
            if not getattr(row, "rights_conflict_notes", None) and spec.get("rights_conflict_notes"):
                row.rights_conflict_notes = spec["rights_conflict_notes"]
                if spec.get("rights_conflict_flag"):
                    row.rights_conflict_flag = True
    db.commit()
    return created


def check_source_rights_eligibility(
    source_or_version: Any,
    *,
    deployment_usage_mode: Optional[str] = None,
    reference_date: Optional[date] = None,
) -> Tuple[bool, str]:
    """Enforce Phase 5C source/document-version rights gates prior to operational evidence activation."""
    mode = (deployment_usage_mode or getattr(settings, "DEPLOYMENT_USAGE_MODE", "non_commercial_advisory")).strip().lower()
    ref_day = reference_date or date.today()

    src_key = getattr(source_or_version, "source_key", None) or getattr(source_or_version, "version_label", None) or "unknown_source"
    raw_rights = getattr(source_or_version, "rights_status", None)
    raw_lic = getattr(source_or_version, "licence_status", None)

    # Respect either Phase 5C rights_status or Phase 5A legacy licence_status updates cleanly
    eff_status = normalize_rights_status(raw_rights)
    if eff_status == "unverified" and raw_lic:
        eff_status = normalize_rights_status(raw_lic)
    elif raw_lic and normalize_rights_status(raw_lic) != eff_status and getattr(source_or_version, "rights_verified_at", None) is None:
        # Honor legacy test or admin updates to licence_status if rights_verified_at wasn't explicitly written
        eff_status = normalize_rights_status(raw_lic)

    expiry = getattr(source_or_version, "rights_expiry_date", None)
    if expiry is not None and expiry < ref_day:
        return (
            False,
            f"Rights expired on {expiry.isoformat()} for source/version '{src_key}'; operational use is blocked until renewed authorization is verified.",
        )

    if eff_status in ("unverified", "permission_pending", "permission_denied", "expired", "superseded"):
        return (
            False,
            f"Source '{src_key}' has rights_status='{eff_status}' (licence_status='{raw_lic}'); operational approval is blocked until reuse permissions are verified.",
        )

    if getattr(source_or_version, "rights_conflict_flag", False) and getattr(source_or_version, "rights_verified_at", None) is None:
        return (
            False,
            f"Unresolved rights conflict on source '{src_key}': verifiable rights clarification is required before operational reuse.",
        )

    if eff_status == "restricted_noncommercial":
        if mode == "commercial":
            return (
                False,
                f"Licence conflict: source '{src_key}' is restricted_noncommercial and cannot be used in commercial deployment mode.",
            )
        attr = (
            getattr(source_or_version, "attribution_requirements", None)
            or getattr(source_or_version, "attribution_requirement", None)
            or ""
        ).strip()
        if not attr:
            return (
                False,
                f"Attribution requirement missing for non-commercial source '{src_key}'.",
            )
        return True, "Non-commercial sharing permitted with preserved institutional attribution."

    if eff_status == "permission_granted":
        if mode == "commercial" and getattr(source_or_version, "commercial_use_allowed", False) is False and getattr(source_or_version, "rights_verified_at", None) is not None:
            return (
                False,
                f"Source '{src_key}' is permission_granted but commercial_use_allowed=false; blocked in commercial deployment mode.",
            )
        return True, "Source rights verified reusable."

    return (
        False,
        f"Source '{src_key}' has unsupported rights_status='{eff_status}'; operational approval blocked.",
    )


def check_source_licence_eligibility(
    source: Any,
    *,
    deployment_usage_mode: str | None = None,
    reference_date: Optional[date] = None,
) -> Tuple[bool, str]:
    """Backward-compatible wrapper around Phase 5C `check_source_rights_eligibility`."""
    return check_source_rights_eligibility(
        source,
        deployment_usage_mode=deployment_usage_mode,
        reference_date=reference_date,
    )
