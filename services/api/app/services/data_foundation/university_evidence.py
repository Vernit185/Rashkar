"""Controlled university/ICAR ingestion, structured PDF candidate extraction, and evidence-review lifecycle."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.data_foundation import (
    AgriculturalEvidenceCandidateModel,
    DataIngestionRunModel,
    DatasetVersionModel,
    DataSourceRegistryModel,
    DataValidationIssueModel,
    EVIDENCE_LIFECYCLE_STATUSES,
    EvidenceReviewAuditModel,
    SourceDocumentModel,
)
from cropnet.services.api.app.services.data_foundation.adapters import (
    extract_pdf_document_pages,
    parse_csv_bytes,
    parse_json_records_bytes,
    parse_xlsx_bytes,
    store_private_dataset_artifact,
    validate_upload_bytes,
)
from cropnet.services.api.app.services.data_foundation.crop_aliases import (
    ensure_canonical_crops_seeded,
    resolve_crop_alias,
)
from cropnet.services.api.app.services.geospatial.constants import AGRO_CLIMATIC_ZONE_BY_CODE

PARSER_VERSION_EVIDENCE = "university_evidence_extractor_v1.0"

ALLOWED_EVIDENCE_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    "imported": ("extracted", "pending_review", "rejected"),
    "extracted": ("pending_review", "rejected"),
    "pending_review": ("approved", "rejected"),
    "approved": ("superseded",),
    "rejected": ("pending_review",),
    "superseded": (),
}

DEFAULT_INSTITUTIONAL_SOURCES: Tuple[Dict[str, Any], ...] = (
    {
        "source_key": "mpkv_rahuri_pop",
        "source_name": "MPKV Rahuri Package of Practices & Krishi Darshani",
        "publisher": "Mahatma Phule Krishi Vidyapeeth (MPKV), Rahuri",
        "source_category": "university_advisory",
        "institution_type": "sau_mpkv",
        "source_url": "https://mpkv.ac.in/",
        "geographic_coverage": "Western Maharashtra (10 districts)",
        "temporal_resolution": "Seasonal / Annual Edition",
        "spatial_resolution": "Agro-Climatic Zone / District",
        "licence_name": "Institutional Academic Reference (Permission Pending Redistribution)",
        "attribution_requirement": "Mahatma Phule Krishi Vidyapeeth (MPKV), Rahuri",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "access_pending",
        "notes": "Publicly viewable university extension materials; formal redistribution/download clearance tracked as access_pending until verified copy ingested by admin.",
    },
    {
        "source_key": "pdkv_akola_pop",
        "source_name": "Dr. PDKV Akola Vidarbha Package of Practices",
        "publisher": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "source_category": "university_advisory",
        "institution_type": "sau_pdkv",
        "source_url": "https://www.pdkv.ac.in/",
        "geographic_coverage": "Vidarbha Region (11 districts)",
        "temporal_resolution": "Seasonal / Annual Edition",
        "spatial_resolution": "Agro-Climatic Zone / District",
        "licence_name": "Institutional Academic Reference (Permission Pending Redistribution)",
        "attribution_requirement": "Dr. Panjabrao Deshmukh Krishi Vidyapeeth (PDKV), Akola",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "access_pending",
    },
    {
        "source_key": "vnmkv_parbhani_pop",
        "source_name": "VNMKV Parbhani Marathwada Krishi Dainandini & Advisories",
        "publisher": "Vasantrao Naik Marathwada Krishi Vidyapeeth (VNMKV), Parbhani",
        "source_category": "university_advisory",
        "institution_type": "sau_vnmkv",
        "source_url": "https://www.vnmkv.ac.in/",
        "geographic_coverage": "Marathwada Region (8 districts)",
        "temporal_resolution": "Seasonal / Annual Edition",
        "spatial_resolution": "Agro-Climatic Zone / District",
        "licence_name": "Institutional Academic Reference (Permission Pending Redistribution)",
        "attribution_requirement": "Vasantrao Naik Marathwada Krishi Vidyapeeth (VNMKV), Parbhani",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "access_pending",
    },
    {
        "source_key": "bskkv_dapoli_pop",
        "source_name": "Dr. BSKKV Dapoli Konkan Horticultural & Field Crop Advisories",
        "publisher": "Dr. Balasaheb Sawant Konkan Krishi Vidyapeeth (BSKKV), Dapoli",
        "source_category": "university_advisory",
        "institution_type": "sau_bskkv",
        "source_url": "https://www.dbskkv.org/",
        "geographic_coverage": "Konkan Region (7 districts including coastal districts)",
        "temporal_resolution": "Seasonal / Annual Edition",
        "spatial_resolution": "Agro-Climatic Zone / District",
        "licence_name": "Institutional Academic Reference (Permission Pending Redistribution)",
        "attribution_requirement": "Dr. Balasaheb Sawant Konkan Krishi Vidyapeeth (BSKKV), Dapoli",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "access_pending",
    },
    {
        "source_key": "icar_maharashtra_advisories",
        "source_name": "ICAR Crop Institutes Package of Practices (Maharashtra)",
        "publisher": "Indian Council of Agricultural Research (ICAR)",
        "source_category": "icar_publication",
        "institution_type": "icar",
        "source_url": "https://icar.org.in/",
        "geographic_coverage": "Maharashtra (Crop-specific institute coverage)",
        "temporal_resolution": "Publication Edition",
        "spatial_resolution": "Agro-Climatic Zone / Region",
        "licence_name": "ICAR Public Reference (Verify publication licence per document)",
        "attribution_requirement": "Indian Council of Agricultural Research (ICAR)",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "access_pending",
    },
    {
        "source_key": "isric_soilgrids_250m",
        "source_name": "ISRIC SoilGrids 2.0 Global Soil Properties",
        "publisher": "ISRIC - World Soil Information",
        "source_category": "soil_layer",
        "institution_type": "international_open",
        "source_url": "https://soilgrids.org/",
        "geographic_coverage": "Global (Covers Maharashtra)",
        "temporal_resolution": "Static 2020 Digital Soil Mapping Release",
        "spatial_resolution": "250m",
        "units_metadata": {"ph": "pH", "soc": "g/kg", "clay_percent": "%", "sand_percent": "%", "silt_percent": "%", "cec": "cmol(c)/kg"},
        "licence_name": "Creative Commons Attribution 4.0 International (CC BY 4.0)",
        "licence_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution_requirement": "ISRIC - World Soil Information (SoilGrids 2.0, 250m mapped predictions; not farm-level lab measurements)",
        "redistribution_allowed": True,
        "licence_status": "verified_reusable",
        "access_status": "available",
    },
    {
        "source_key": "icar_nbsslup_bhoomi",
        "source_name": "ICAR-NBSS&LUP BHOOMI Geoportal Soil Series & Land Degradation Maps",
        "publisher": "ICAR - National Bureau of Soil Survey and Land Use Planning (NBSS&LUP), Nagpur",
        "source_category": "soil_layer",
        "institution_type": "icar",
        "source_url": "https://bhoomigeoportal-nbsslup.in/geoserver",
        "geographic_coverage": "India / Maharashtra (District & State Scales)",
        "temporal_resolution": "2021 Release",
        "spatial_resolution": "1:50,000 to 1:250,000",
        "licence_name": "ICAR Institutional Access Policy (Credentials Required)",
        "attribution_requirement": "ICAR-NBSS&LUP, Nagpur",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "restricted",
        "notes": "GeoServer endpoint returns HTTP 403 Forbidden without institutional credentials; metadata registered as access_pending.",
    },
    {
        "source_key": "nasa_power_climatology",
        "source_name": "NASA POWER Agroclimatology Normals & Time Series",
        "publisher": "NASA Langley Research Center",
        "source_category": "climate_history",
        "institution_type": "international_open",
        "source_url": "https://power.larc.nasa.gov/",
        "geographic_coverage": "Global Gridded (0.5 x 0.625 deg; covers Maharashtra)",
        "temporal_resolution": "Monthly Climatology (30-year) / Daily",
        "spatial_resolution": "0.5 x 0.625 degree grid",
        "units_metadata": {"rainfall_mm": "mm", "temperature_c": "degC"},
        "licence_name": "NASA Open Data Policy (Public Domain)",
        "attribution_requirement": "NASA Langley Research Center POWER Project",
        "redistribution_allowed": True,
        "licence_status": "verified_reusable",
        "access_status": "available",
    },
    {
        "source_key": "imd_historical_sowing",
        "source_name": "IMD Historical Normal Sowing Dates & Crop Weather Calendars",
        "publisher": "India Meteorological Department (IMD)",
        "source_category": "climate_history",
        "institution_type": "government",
        "source_url": "https://imdpune.gov.in/",
        "geographic_coverage": "Maharashtra Subdivisions / Selected Districts",
        "temporal_resolution": "Historical Multi-Year Reference",
        "spatial_resolution": "District / Meteorological Subdivision",
        "licence_name": "Government of India Public Reference (Verify Redistribution Permission)",
        "attribution_requirement": "India Meteorological Department (IMD), Pune",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "access_pending",
        "notes": "Historical IMD sowing-date publications represent historical reference evidence only, never automatic current-season sowing calendars.",
    },
    {
        "source_key": "mrsac_maharashtra_boundaries",
        "source_name": "MRSAC / Survey of India Maharashtra Administrative & Agro-Climatic Polygons",
        "publisher": "Maharashtra Remote Sensing Applications Centre (MRSAC)",
        "source_category": "spatial_boundary",
        "institution_type": "government",
        "source_url": "https://mrsac.gov.in/",
        "geographic_coverage": "Maharashtra Statewide (Pending verified vector acquisition)",
        "temporal_resolution": "Official GIS Release",
        "spatial_resolution": "Vector Boundaries",
        "licence_name": "Government Institutional GIS Licence (Pending Download Clearance)",
        "attribution_requirement": "MRSAC / Survey of India",
        "redistribution_allowed": False,
        "licence_status": "access_pending",
        "access_status": "access_pending",
        "notes": "Registered as access_pending; statewide polygons cannot be fabricated until official reusable vector files are uploaded.",
    },
)


class EvidencePipelineError(ValueError):
    """Raised on university evidence ingestion, extraction, or illegal review transitions."""


@dataclass(frozen=True)
class EvidenceIngestionSummary:
    document_id: str
    dataset_version_id: str
    ingestion_run_id: str
    candidates_extracted: int
    status: str


def ensure_default_institutional_sources(db: Session) -> int:
    """Idempotently populate institutional source registry entries without inventing licences or operational data."""
    created = 0
    existing = {r.source_key for r in db.query(DataSourceRegistryModel.source_key).all()}
    for item in DEFAULT_INSTITUTIONAL_SOURCES:
        if item["source_key"] not in existing:
            db.add(DataSourceRegistryModel(**item))
            created += 1
    if created:
        db.commit()
    return created


def _map_zone_raw_strict(raw_zone: Optional[str]) -> Tuple[Optional[str], str]:
    """Map zone string only on exact canonical code or verified label; never auto-equate different nomenclature."""
    if not raw_zone or not raw_zone.strip():
        return None, "unmapped"
    cleaned = raw_zone.strip()
    upper = cleaned.upper()
    if upper in AGRO_CLIMATIC_ZONE_BY_CODE:
        return upper, "mapped"
    for code, spec in AGRO_CLIMATIC_ZONE_BY_CODE.items():
        if cleaned.lower() in (spec.name.lower(), spec.label.lower()):
            return code, "mapped"
    return None, "ambiguous_review_required"


def _extract_field(block: str, patterns: Tuple[str, ...]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, block, flags=re.IGNORECASE)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return None


def _parse_text_blocks_to_candidates(pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deterministic pattern extractor for structured agronomic passages with page provenance."""
    candidates: List[Dict[str, Any]] = []
    for p in pages:
        page_num = p["page_number"]
        text = p["text"]
        if not text:
            continue
        blocks = [b.strip() for b in re.split(r"\n\s*\n+", text) if len(b.strip()) >= 25]
        if not blocks:
            blocks = [text]

        for b_idx, block in enumerate(blocks, start=1):
            crop = _extract_field(block, (r"(?:Crop|पिक)\s*[:\-]\s*([^\n;]+)",))
            variety = _extract_field(block, (r"(?:Variet(?:y|ies)|Cultivar)\s*[:\-]\s*([^\n;]+)",))
            zone = _extract_field(block, (r"(?:Agro[\-\s]?Climatic\s*Zone|Zone|Region)\s*[:\-]\s*([^\n;]+)",))
            district_app = _extract_field(block, (r"(?:Districts?|Source Applicability|Applicability)\s*[:\-]\s*([^\n;]+)",))
            soil_cond = _extract_field(block, (r"(?:Soil(?:\s*Conditions?)?)\s*[:\-]\s*([^\n;]+)",))
            season = _extract_field(block, (r"(?:Season)\s*[:\-]\s*([^\n;]+)",))
            sowing = _extract_field(block, (r"(?:Sowing\s*Window|Planting\s*Time)\s*[:\-]\s*([^\n;]+)",))
            duration = _extract_field(block, (r"(?:Duration|Maturity)\s*[:\-]\s*([^\n;]+)",))
            seed_rate = _extract_field(block, (r"(?:Seed\s*Rate)\s*[:\-]\s*([^\n;]+)",))
            spacing = _extract_field(block, (r"(?:Spacing)\s*[:\-]\s*([^\n;]+)",))
            nutrient = _extract_field(block, (r"(?:Nutrients?|Fertilizer\s*Dose|NPK)\s*[:\-]\s*([^\n;]+)",))
            irrigation = _extract_field(block, (r"(?:Irrigation)\s*[:\-]\s*([^\n;]+)",))
            protection = _extract_field(block, (r"(?:Crop\s*Protection|Plant\s*Protection)\s*[:\-]\s*([^\n;]+)",))

            # Only emit a candidate if at least a crop or variety/recommendation attribute was explicitly present
            if any((crop, variety, sowing, seed_rate, nutrient, soil_cond)):
                candidates.append(
                    {
                        "crop_name_raw": crop,
                        "variety": variety,
                        "agro_climatic_zone_raw": zone,
                        "district_applicability": district_app,
                        "soil_conditions": soil_cond,
                        "season": season,
                        "sowing_window": sowing,
                        "duration_days": duration,
                        "seed_rate": seed_rate,
                        "spacing": spacing,
                        "nutrient_guidance": nutrient,
                        "irrigation_guidance": irrigation,
                        "crop_protection": protection,
                        "source_applicability": district_app or zone,
                        "page_or_table_ref": f"Page {page_num}, Section {b_idx}",
                        "supporting_passage": block[:1500],
                    }
                )
    return candidates


def ingest_university_or_icar_publication(
    db: Session,
    *,
    source_key: str,
    version_label: str,
    document_title: str,
    publisher_institution: str,
    raw_bytes: bytes,
    filename: str,
    mime_type: str = "application/pdf",
    publication_date: Optional[date] = None,
    edition: Optional[str] = None,
    triggered_by: Optional[str] = None,
) -> EvidenceIngestionSummary:
    """Ingest university/ICAR PDF or structured JSON/CSV/XLSX into non-operative evidence candidates."""
    ensure_default_institutional_sources(db)
    ensure_canonical_crops_seeded(db)

    src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.source_key == source_key).first()
    if src is None:
        raise EvidencePipelineError(f"Source '{source_key}' is not registered.")
    if src.licence_status != "verified_reusable":
        raise EvidencePipelineError(
            f"Source '{source_key}' has licence_status='{src.licence_status}'. "
            "Confirm verified licensing/redistribution permission before operational ingestion."
        )

    fmt, sha256, size_bytes = validate_upload_bytes(raw_bytes, filename)
    if fmt not in ("pdf", "json", "csv", "xlsx"):
        raise EvidencePipelineError(f"Publication ingestion expects PDF, JSON, CSV, or XLSX; received '{fmt}'.")

    existing_sha = (
        db.query(DatasetVersionModel)
        .filter(
            DatasetVersionModel.source_id == src.id,
            DatasetVersionModel.content_sha256 == sha256,
        )
        .first()
    )
    if existing_sha is not None:
        doc = db.query(SourceDocumentModel).filter(SourceDocumentModel.dataset_version_id == existing_sha.id).first()
        run = db.query(DataIngestionRunModel).filter(DataIngestionRunModel.dataset_version_id == existing_sha.id).first()
        count = (
            db.query(AgriculturalEvidenceCandidateModel)
            .filter(AgriculturalEvidenceCandidateModel.dataset_version_id == existing_sha.id)
            .count()
        )
        return EvidenceIngestionSummary(
            document_id=doc.id if doc else "",
            dataset_version_id=existing_sha.id,
            ingestion_run_id=run.id if run else "",
            candidates_extracted=count,
            status="already_ingested",
        )

    existing_ver = (
        db.query(DatasetVersionModel)
        .filter(
            DatasetVersionModel.source_id == src.id,
            DatasetVersionModel.version_label == version_label,
        )
        .first()
    )
    if existing_ver is not None:
        raise EvidencePipelineError(
            f"Dataset version '{version_label}' already exists for '{source_key}'; create a new version_label."
        )

    pages_payload: Optional[List[Dict[str, Any]]] = None
    parsed_candidates: List[Dict[str, Any]] = []
    if fmt == "pdf":
        pdf_doc = extract_pdf_document_pages(raw_bytes, filename)
        pages_payload = pdf_doc.pages
        page_count = pdf_doc.page_count
        parsed_candidates = _parse_text_blocks_to_candidates(pdf_doc.pages)
    elif fmt == "json":
        _, records = parse_json_records_bytes(raw_bytes)
        page_count = 1
        parsed_candidates = records
    elif fmt == "csv":
        _, records = parse_csv_bytes(raw_bytes)
        page_count = 1
        parsed_candidates = records
    else:
        _, records = parse_xlsx_bytes(raw_bytes)
        page_count = 1
        parsed_candidates = records

    storage_uri = store_private_dataset_artifact(
        source_key=source_key,
        version_label=version_label,
        filename=filename,
        raw_bytes=raw_bytes,
    )

    version_row = DatasetVersionModel(
        source_id=src.id,
        version_label=version_label,
        dataset_title=document_title,
        source_url=src.source_url,
        access_date=date.today(),
        publication_date=publication_date,
        geographic_coverage=src.geographic_coverage,
        temporal_resolution=src.temporal_resolution,
        spatial_resolution=src.spatial_resolution,
        licence_name=src.licence_name,
        attribution_requirement=src.attribution_requirement,
        redistribution_allowed=src.redistribution_allowed,
        content_sha256=sha256,
        parser_version=PARSER_VERSION_EVIDENCE,
        file_format=fmt,
        file_size_bytes=size_bytes,
        storage_uri=storage_uri,
        status="ingested",
        created_by=triggered_by,
    )
    db.add(version_row)
    db.flush()

    run_row = DataIngestionRunModel(
        dataset_version_id=version_row.id,
        triggered_by=triggered_by,
        adapter_name=f"publication_{fmt}",
        parser_version=PARSER_VERSION_EVIDENCE,
        status="started",
        records_total=len(parsed_candidates),
    )
    db.add(run_row)
    db.flush()

    doc_row = SourceDocumentModel(
        dataset_version_id=version_row.id,
        source_id=src.id,
        filename=filename,
        mime_type=mime_type,
        storage_uri=storage_uri,
        content_sha256=sha256,
        publisher_institution=publisher_institution,
        document_title=document_title,
        publication_date=publication_date,
        edition=edition,
        page_count=page_count,
        extracted_pages_json=pages_payload,
    )
    db.add(doc_row)
    db.flush()

    created_count = 0
    warning_count = 0
    for idx, cand in enumerate(parsed_candidates, start=1):
        passage = str(cand.get("supporting_passage") or "").strip()
        page_ref = str(cand.get("page_or_table_ref") or f"Row {idx}").strip()
        if not passage:
            warning_count += 1
            db.add(
                DataValidationIssueModel(
                    ingestion_run_id=run_row.id,
                    dataset_version_id=version_row.id,
                    severity="warning",
                    issue_code="missing_supporting_passage",
                    row_number=idx,
                    message=f"Candidate #{idx} omitted because exact supporting_passage citation is missing.",
                )
            )
            continue

        crop_raw = cand.get("crop_name_raw")
        alias_info = resolve_crop_alias(db, str(crop_raw) if crop_raw else None)
        zone_raw = cand.get("agro_climatic_zone_raw")
        zone_code, zone_status = _map_zone_raw_strict(str(zone_raw) if zone_raw else None)

        # Extracted candidates NEVER start as approved; they begin in pending_review / extracted
        cand_row = AgriculturalEvidenceCandidateModel(
            document_id=doc_row.id,
            dataset_version_id=version_row.id,
            review_status="pending_review",
            crop_name_raw=str(crop_raw) if crop_raw else None,
            canonical_crop_code=alias_info["canonical_crop_code"],
            variety=cand.get("variety"),
            agro_climatic_zone_raw=str(zone_raw) if zone_raw else None,
            agro_climatic_zone_code=zone_code,
            zone_mapping_status=zone_status,
            district_applicability=cand.get("district_applicability"),
            soil_conditions=cand.get("soil_conditions"),
            season=cand.get("season"),
            sowing_window=cand.get("sowing_window"),
            duration_days=str(cand.get("duration_days")) if cand.get("duration_days") is not None else None,
            seed_rate=cand.get("seed_rate"),
            spacing=cand.get("spacing"),
            nutrient_guidance=cand.get("nutrient_guidance"),
            irrigation_guidance=cand.get("irrigation_guidance"),
            crop_protection=cand.get("crop_protection"),
            source_applicability=cand.get("source_applicability"),
            publication_date=publication_date,
            edition=edition,
            page_or_table_ref=page_ref,
            supporting_passage=passage,
            extraction_method=f"deterministic_{fmt}_extractor",
            extraction_notes=(
                "Zone nomenclature requires explicit reviewer mapping."
                if zone_status == "ambiguous_review_required"
                else None
            ),
        )
        db.add(cand_row)
        db.flush()

        db.add(
            EvidenceReviewAuditModel(
                candidate_id=cand_row.id,
                previous_status="extracted",
                new_status="pending_review",
                actor_id=triggered_by or "system_extractor",
                comment="Extracted with verbatim supporting passage; awaits authorized human review.",
                snapshot_json={
                    "crop_name_raw": cand_row.crop_name_raw,
                    "variety": cand_row.variety,
                    "page_or_table_ref": cand_row.page_or_table_ref,
                },
            )
        )
        created_count += 1

    run_row.records_ingested = created_count
    run_row.anomaly_count = warning_count
    run_row.status = "completed_with_warnings" if warning_count > 0 else "completed"
    run_row.completed_at = datetime.utcnow()
    db.commit()

    return EvidenceIngestionSummary(
        document_id=doc_row.id,
        dataset_version_id=version_row.id,
        ingestion_run_id=run_row.id,
        candidates_extracted=created_count,
        status=run_row.status,
    )


def transition_evidence_status(
    db: Session,
    *,
    candidate_id: str,
    target_status: str,
    reviewer_id: str,
    reviewer_email: Optional[str] = None,
    comment: Optional[str] = None,
    superseded_by_id: Optional[str] = None,
    reviewed_zone_code: Optional[str] = None,
    reviewed_canonical_crop_code: Optional[str] = None,
) -> AgriculturalEvidenceCandidateModel:
    """Apply audited lifecycle transition (`approved`, `rejected`, `superseded`, etc.) by authorized reviewer."""
    if target_status not in EVIDENCE_LIFECYCLE_STATUSES:
        raise EvidencePipelineError(f"Unsupported review status '{target_status}'.")

    cand = (
        db.query(AgriculturalEvidenceCandidateModel)
        .filter(AgriculturalEvidenceCandidateModel.id == candidate_id)
        .first()
    )
    if cand is None:
        raise EvidencePipelineError(f"Evidence candidate '{candidate_id}' not found.")

    allowed = ALLOWED_EVIDENCE_TRANSITIONS.get(cand.review_status, ())
    if target_status not in allowed:
        raise EvidencePipelineError(
            f"Illegal evidence review transition from '{cand.review_status}' to '{target_status}'. Allowed: {allowed}."
        )

    if reviewed_zone_code is not None:
        z_upper = reviewed_zone_code.strip().upper()
        if z_upper not in AGRO_CLIMATIC_ZONE_BY_CODE:
            raise EvidencePipelineError(
                f"Invalid Maharashtra agro-climatic zone code '{reviewed_zone_code}'. Must be one of {sorted(AGRO_CLIMATIC_ZONE_BY_CODE.keys())}."
            )
        cand.agro_climatic_zone_code = z_upper
        cand.zone_mapping_status = "mapped"

    if reviewed_canonical_crop_code is not None:
        cand.canonical_crop_code = reviewed_canonical_crop_code.strip()

    prev = cand.review_status
    now = datetime.utcnow()
    cand.review_status = target_status
    cand.reviewed_by = reviewer_id
    cand.reviewed_at = now
    if comment is not None:
        cand.review_notes = comment
    if target_status == "superseded" and superseded_by_id:
        cand.superseded_by_id = superseded_by_id
    cand.updated_at = now

    db.add(
        EvidenceReviewAuditModel(
            candidate_id=cand.id,
            previous_status=prev,
            new_status=target_status,
            actor_id=reviewer_id,
            actor_email=reviewer_email,
            comment=comment,
            snapshot_json={
                "agro_climatic_zone_code": cand.agro_climatic_zone_code,
                "canonical_crop_code": cand.canonical_crop_code,
                "page_or_table_ref": cand.page_or_table_ref,
            },
        )
    )
    db.commit()
    db.refresh(cand)
    return cand


def list_approved_evidence_candidates(
    db: Session,
    *,
    canonical_crop_code: Optional[str] = None,
    zone_code: Optional[str] = None,
) -> List[AgriculturalEvidenceCandidateModel]:
    """Return ONLY reviewer-approved (never pending/extracted/rejected/superseded) evidence records."""
    q = db.query(AgriculturalEvidenceCandidateModel).filter(
        AgriculturalEvidenceCandidateModel.review_status == "approved"
    )
    if canonical_crop_code:
        q = q.filter(AgriculturalEvidenceCandidateModel.canonical_crop_code == canonical_crop_code)
    if zone_code:
        q = q.filter(AgriculturalEvidenceCandidateModel.agro_climatic_zone_code == zone_code)
    return q.all()
