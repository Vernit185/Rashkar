"""Controlled allowlisted URL ingestion and private artifact extraction for official agricultural publications."""

from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.data_foundation import (
    AgriculturalEvidenceCandidateModel,
    DataIngestionRunModel,
    DatasetVersionModel,
    DataSourceRegistryModel,
    DataValidationIssueModel,
    EvidenceReviewAuditModel,
    SourceDocumentModel,
)
from cropnet.services.api.app.services.data_foundation.adapters import (
    MAX_DATASET_UPLOAD_BYTES,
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
from cropnet.services.api.app.services.evidence_activation.extractor import (
    EXTRACTOR_VERSION,
    ExtractedDocumentResult,
    _strict_map_zone,
    extract_html_document,
    extract_pdf_with_ocr_fallback,
)
from cropnet.services.api.app.services.evidence_activation.sources_catalog import (
    ALLOWED_INSTITUTIONAL_DOMAINS,
    normalize_rights_status,
    seed_official_evidence_sources,
)
from cropnet.services.api.app.services.soil_ocr.ollama_client import OllamaOCRClient

logger = logging.getLogger(__name__)

_ALLOWED_CONTENT_TYPES = (
    "application/pdf",
    "text/html",
    "application/xhtml+xml",
)


class AllowlistSecurityError(ValueError):
    """Raised when a URL or redirect escapes HTTPS or the official institutional domain allowlist."""


class ControlledUrlIngestionError(ValueError):
    """Raised when URL fetch, content validation, deduplication, or extraction fails."""


def validate_allowlisted_url(url: str) -> str:
    """Strictly validate HTTPS scheme and exact allowlisted institutional hostname."""
    if not url or not url.strip():
        raise AllowlistSecurityError("Target URL must not be empty.")
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() != "https":
        raise AllowlistSecurityError(f"Only HTTPS URLs are permitted for ingestion; got scheme '{parsed.scheme}'.")
    if parsed.username or parsed.password:
        raise AllowlistSecurityError("Embedded URL credentials are prohibited.")
    host = (parsed.hostname or "").lower().strip()
    if host not in ALLOWED_INSTITUTIONAL_DOMAINS:
        raise AllowlistSecurityError(
            f"Domain '{host}' is not in the explicit institutional allowlist {ALLOWED_INSTITUTIONAL_DOMAINS}."
        )
    return url.strip()


def _normalize_content_type(raw_ct: Optional[str], url_or_name: str) -> str:
    ct = (raw_ct or "").split(";")[0].strip().lower()
    if ct in _ALLOWED_CONTENT_TYPES:
        return ct
    if (not ct or ct == "application/octet-stream") and url_or_name.lower().split("?")[0].endswith(".pdf"):
        return "application/pdf"
    raise ControlledUrlIngestionError(
        f"Unsupported Content-Type '{ct or 'unknown'}' from '{url_or_name}'. Allowed: application/pdf, text/html."
    )


def _fetch_allowlisted_bytes(
    url: str,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    timeout_seconds: float = 25.0,
) -> Tuple[bytes, str, str, int]:
    """Download an official URL with strict TLS, hop-by-hop redirect allowlisting, MIME check, and size limit."""
    current_url = validate_allowlisted_url(url)
    max_redirects = 5
    client_kwargs: Dict[str, Any] = {
        "timeout": timeout_seconds,
        "verify": True,
        "follow_redirects": False,
        "headers": {"User-Agent": "CropNet-Agronomic-Evidence-Collector/1.0 (+https://cropnet.local)"},
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        for _ in range(max_redirects + 1):
            validate_allowlisted_url(current_url)
            try:
                resp = client.get(current_url)
            except Exception as exc:
                raise ControlledUrlIngestionError(f"Network/TLS error fetching '{current_url}': {exc}") from exc

            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    raise ControlledUrlIngestionError(f"Redirect response ({resp.status_code}) missing Location header.")
                next_url = urljoin(current_url, loc)
                validate_allowlisted_url(next_url)
                current_url = next_url
                continue

            if resp.status_code != 200:
                raise ControlledUrlIngestionError(
                    f"Official server returned HTTP {resp.status_code} for '{current_url}'."
                )

            content_len_hdr = resp.headers.get("content-length")
            if content_len_hdr and content_len_hdr.isdigit() and int(content_len_hdr) > MAX_DATASET_UPLOAD_BYTES:
                raise ControlledUrlIngestionError(
                    f"Response Content-Length ({content_len_hdr} bytes) exceeds 50 MB limit."
                )

            raw_bytes = resp.content
            if not raw_bytes:
                raise ControlledUrlIngestionError(f"Downloaded empty response from '{current_url}'.")
            if len(raw_bytes) > MAX_DATASET_UPLOAD_BYTES:
                raise ControlledUrlIngestionError(
                    f"Downloaded payload ({len(raw_bytes)} bytes) exceeds 50 MB limit."
                )

            mime = _normalize_content_type(resp.headers.get("content-type"), current_url)
            return raw_bytes, mime, current_url, resp.status_code

    raise ControlledUrlIngestionError(f"Exceeded maximum redirects ({max_redirects}) for '{url}'.")


def _flag_candidate_conflicts(db: Session, candidates: List[AgriculturalEvidenceCandidateModel]) -> None:
    """Flag potential value conflicts across pending/approved candidates for manual resolution."""
    by_key: Dict[Tuple[str, str, str], List[AgriculturalEvidenceCandidateModel]] = {}
    existing = db.query(AgriculturalEvidenceCandidateModel).all()
    for c in existing:
        if c.canonical_crop_code and c.candidate_fact_type:
            k = (c.canonical_crop_code, c.candidate_fact_type, (c.geography_original or "*").lower())
            by_key.setdefault(k, []).append(c)

    for c in candidates:
        if not (c.canonical_crop_code and c.candidate_fact_type):
            continue
        k = (c.canonical_crop_code, c.candidate_fact_type, (c.geography_original or "*").lower())
        peers = by_key.get(k, [])
        vals = {
            (p.extracted_value_raw or "").strip().lower()
            for p in peers
            if (p.extracted_value_raw or "").strip()
        }
        if len(vals) > 1:
            c.conflict_flags_json = [
                f"Conflicting values extracted for {c.canonical_crop_code}/{c.candidate_fact_type} ({len(vals)} distinct values)."
            ]


def ingest_official_source_bytes(
    db: Session,
    *,
    source_key: str,
    raw_bytes: bytes,
    filename: str,
    mime_type: str,
    version_label: Optional[str] = None,
    document_title: Optional[str] = None,
    publication_date: Optional[date] = None,
    edition: Optional[str] = None,
    source_url: Optional[str] = None,
    final_url: Optional[str] = None,
    http_status_code: Optional[int] = None,
    fetch_status: str = "uploaded",
    triggered_by: Optional[str] = None,
    ocr_client: Optional[OllamaOCRClient] = None,
) -> Dict[str, Any]:
    """Deduplicate, archive privately, extract page provenance, and stage non-operative candidates."""
    seed_official_evidence_sources(db)
    ensure_canonical_crops_seeded(db)

    src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.source_key == source_key).first()
    if src is None:
        raise ControlledUrlIngestionError(f"Source '{source_key}' is not registered.")
    now = datetime.utcnow()
    src.last_attempted_at = now
    eff_rights = normalize_rights_status(getattr(src, "rights_status", None) or src.licence_status)
    if eff_rights in ("permission_denied", "expired") or (
        getattr(src, "rights_expiry_date", None) is not None and src.rights_expiry_date < date.today()
    ):
        raise ControlledUrlIngestionError(
            f"Rights gate blocked ingestion for '{source_key}': rights_status='{eff_rights}'."
        )

    if not raw_bytes:
        raise ControlledUrlIngestionError("Payload cannot be empty.")
    if len(raw_bytes) > MAX_DATASET_UPLOAD_BYTES:
        raise ControlledUrlIngestionError(f"Payload exceeds {MAX_DATASET_UPLOAD_BYTES} bytes limit.")

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    size_bytes = len(raw_bytes)
    eff_title = document_title or src.source_name
    eff_ver = version_label or f"{src.publication_year or 'undated'}-{sha256[:8]}"

    # SHA-256 content deduplication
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
        cand_count = (
            db.query(AgriculturalEvidenceCandidateModel)
            .filter(AgriculturalEvidenceCandidateModel.dataset_version_id == existing_sha.id)
            .count()
        )
        return {
            "status": "already_ingested",
            "source_key": source_key,
            "dataset_version_id": existing_sha.id,
            "document_id": doc.id if doc else None,
            "content_sha256": sha256,
            "candidates_extracted": cand_count,
            "licence_status": src.licence_status,
        }

    is_html = "html" in mime_type.lower() or filename.lower().endswith((".html", ".htm"))
    is_pdf = "pdf" in mime_type.lower() or filename.lower().endswith(".pdf")

    if is_pdf:
        fmt = "pdf"
        extracted: ExtractedDocumentResult = extract_pdf_with_ocr_fallback(
            db,
            raw_bytes=raw_bytes,
            filename=filename,
            publication_year=src.publication_year,
            default_source_region=src.geographic_coverage,
            is_icar_2025=(source_key == "icar_kharif_agro_advisories_2025"),
            source_key=source_key,
            language_hint=getattr(src, "language_code", None),
            ocr_client=ocr_client,
        )
        cand_dicts = extracted.candidates
        pages_payload = extracted.pages
        page_count = extracted.page_count
        ocr_pages = extracted.ocr_pages_count
        is_scanned_doc = bool(
            ocr_pages > 0 or extracted.ocr_unavailable_pages or any(p.get("extraction_mode") == "native_empty" for p in pages_payload)
        )
        warnings = extracted.warnings
    elif is_html:
        fmt = "html"
        extracted = extract_html_document(
            db,
            raw_bytes=raw_bytes,
            source_url=source_url or src.source_url or filename,
            publication_year=src.publication_year,
            default_source_region=src.geographic_coverage,
            source_key=source_key,
            language_hint=getattr(src, "language_code", None),
        )
        cand_dicts = extracted.candidates
        pages_payload = extracted.pages
        page_count = extracted.page_count
        ocr_pages = 0
        is_scanned_doc = False
        warnings = extracted.warnings
    else:
        fmt, _, _ = validate_upload_bytes(raw_bytes, filename)
        if fmt == "json":
            _, recs = parse_json_records_bytes(raw_bytes)
        elif fmt == "csv":
            _, recs = parse_csv_bytes(raw_bytes)
        else:
            _, recs = parse_xlsx_bytes(raw_bytes)
        cand_dicts = recs
        pages_payload = [{"page_number": 1, "text": f"Structured {fmt.upper()} import ({len(recs)} rows)", "extraction_mode": fmt}]
        page_count = 1
        ocr_pages = 0
        is_scanned_doc = False
        warnings = []

    # When reuse rights are unclear (permission_pending / unverified), do NOT copy full copyrighted publication
    # to disk or DB; store only minimum permitted excerpts + checksum & source URL reference.
    if eff_rights in ("permission_pending", "unverified") and not src.redistribution_allowed:
        storage_uri = "memory_redacted_pending_permission"
        stored_pages_payload = [
            {
                "page_number": p.get("page_number"),
                "text": (p.get("text") or "")[:400],
                "excerpt_only": True,
                "extraction_mode": p.get("extraction_mode"),
                "ocr_status": p.get("ocr_status"),
            }
            for p in pages_payload
        ]
    else:
        storage_uri = store_private_dataset_artifact(
            source_key=source_key,
            version_label=eff_ver,
            filename=filename,
            raw_bytes=raw_bytes,
        )
        stored_pages_payload = pages_payload

    version_row = DatasetVersionModel(
        source_id=src.id,
        version_label=eff_ver,
        dataset_title=eff_title,
        source_url=source_url or src.source_url,
        access_date=date.today(),
        publication_date=publication_date,
        geographic_coverage=src.geographic_coverage,
        temporal_resolution=src.temporal_resolution,
        spatial_resolution=src.spatial_resolution,
        licence_name=src.licence_name,
        licence_url=getattr(src, "licence_url", None),
        attribution_requirement=src.attribution_requirement,
        redistribution_allowed=src.redistribution_allowed,
        rights_status=eff_rights,
        rights_holder=getattr(src, "rights_holder", None) or src.publisher,
        licence_identifier=getattr(src, "licence_identifier", None),
        permission_evidence=getattr(src, "permission_evidence", None),
        permission_evidence_uri=getattr(src, "permission_evidence_uri", None),
        permitted_use=getattr(src, "permitted_use", None) or getattr(src, "permitted_usage", None),
        commercial_use_allowed=bool(getattr(src, "commercial_use_allowed", False)),
        derivative_works_allowed=bool(getattr(src, "derivative_works_allowed", False)),
        excerpt_allowed=bool(getattr(src, "excerpt_allowed", True)),
        attribution_requirements=getattr(src, "attribution_requirements", None) or src.attribution_requirement,
        territorial_restrictions=getattr(src, "territorial_restrictions", None),
        rights_expiry_date=getattr(src, "rights_expiry_date", None),
        rights_verified_by=getattr(src, "rights_verified_by", None),
        rights_verified_at=getattr(src, "rights_verified_at", None),
        rights_conflict_flag=bool(getattr(src, "rights_conflict_flag", False)),
        rights_conflict_notes=getattr(src, "rights_conflict_notes", None),
        third_party_materials_restricted=bool(getattr(src, "third_party_materials_restricted", False)),
        third_party_materials_notes=getattr(src, "third_party_materials_notes", None),
        content_sha256=sha256,
        parser_version=EXTRACTOR_VERSION,
        file_format=fmt,
        file_size_bytes=size_bytes,
        storage_uri=storage_uri,
        status="ingested_pending_review",
        created_by=triggered_by,
    )
    db.add(version_row)
    db.flush()

    run_row = DataIngestionRunModel(
        dataset_version_id=version_row.id,
        triggered_by=triggered_by,
        adapter_name=f"evidence_activation_{fmt}",
        parser_version=EXTRACTOR_VERSION,
        status="started",
        records_total=len(cand_dicts),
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
        publisher_institution=src.publisher,
        document_title=eff_title,
        publication_date=publication_date,
        edition=edition,
        page_count=page_count,
        extracted_pages_json=stored_pages_payload,
        source_url=source_url or src.source_url,
        fetch_status=fetch_status,
        http_status_code=http_status_code,
        final_url=final_url,
        ocr_pages_count=ocr_pages,
        language_code=getattr(src, "language_code", None),
        publication_year=src.publication_year,
        is_scanned=is_scanned_doc,
        extraction_summary_json={
            "warnings": warnings,
            "ocr_pages_count": ocr_pages,
            "candidates_extracted": len(cand_dicts),
        },
    )
    db.add(doc_row)
    db.flush()

    for w_msg in warnings:
        db.add(
            DataValidationIssueModel(
                ingestion_run_id=run_row.id,
                dataset_version_id=version_row.id,
                severity="warning",
                issue_code="extraction_or_ocr_warning",
                message=w_msg,
            )
        )

    created_models: List[AgriculturalEvidenceCandidateModel] = []
    for idx, cd in enumerate(cand_dicts, start=1):
        passage = str(cd.get("supporting_passage") or "").strip()
        page_ref = str(cd.get("page_or_table_ref") or f"Row {idx}").strip()
        if not passage:
            continue

        crop_raw = cd.get("crop_name_raw")
        canonical_code = cd.get("canonical_crop_code")
        ambig_crop = bool(cd.get("ambiguous_crop_flag"))
        if crop_raw and not canonical_code:
            alias_info = resolve_crop_alias(db, str(crop_raw))
            canonical_code = alias_info.get("canonical_crop_code")
            ambig_crop = alias_info.get("status") not in ("mapped", "approved")

        zone_code = cd.get("agro_climatic_zone_code")
        zone_status = cd.get("zone_mapping_status", "unmapped")
        if not zone_code and cd.get("agro_climatic_zone_raw"):
            zone_code, zone_status = _strict_map_zone(str(cd.get("agro_climatic_zone_raw")))

        cand_model = AgriculturalEvidenceCandidateModel(
            document_id=doc_row.id,
            dataset_version_id=version_row.id,
            review_status="pending_review",
            crop_name_raw=str(crop_raw) if crop_raw else None,
            canonical_crop_code=canonical_code,
            variety=cd.get("variety"),
            agro_climatic_zone_raw=cd.get("agro_climatic_zone_raw"),
            agro_climatic_zone_code=zone_code,
            zone_mapping_status=zone_status,
            district_applicability=cd.get("district_applicability"),
            soil_conditions=cd.get("soil_conditions"),
            season=cd.get("season"),
            sowing_window=cd.get("sowing_window"),
            duration_days=str(cd.get("duration_days")) if cd.get("duration_days") is not None else None,
            seed_rate=cd.get("seed_rate"),
            spacing=cd.get("spacing"),
            nutrient_guidance=cd.get("nutrient_guidance"),
            irrigation_guidance=cd.get("irrigation_guidance"),
            crop_protection=cd.get("crop_protection"),
            source_applicability=cd.get("source_applicability"),
            publication_date=publication_date,
            edition=edition,
            page_or_table_ref=page_ref,
            supporting_passage=passage,
            extraction_method=cd.get("extraction_method", f"deterministic_{fmt}_extractor"),
            candidate_fact_type=cd.get("candidate_fact_type"),
            extracted_value_raw=cd.get("extracted_value_raw"),
            extracted_value_normalized=cd.get("extracted_value_normalized"),
            extracted_unit=cd.get("extracted_unit"),
            evidence_tier=cd.get("evidence_tier", "tier_2"),
            temporal_status=cd.get("temporal_status", "historical_unconfirmed"),
            applicable_year=cd.get("applicable_year", src.publication_year),
            geography_original=cd.get("geography_original"),
            vidarbha_districts_json=cd.get("vidarbha_districts_json"),
            missing_unit_flag=bool(cd.get("missing_unit_flag")),
            ambiguous_crop_flag=ambig_crop,
            uncertain_geography_flag=bool(cd.get("uncertain_geography_flag")),
            evidence_category=cd.get("evidence_category", "baseline_recommendation"),
            source_region_zone=cd.get("source_region_zone"),
            taluka_exceptions=cd.get("taluka_exceptions"),
            language_code=cd.get("language_code") or getattr(src, "language_code", None),
            contains_third_party_material=bool(cd.get("contains_third_party_material", False)),
            third_party_rights_note=cd.get("third_party_rights_note"),
            ai_generated_fraction_note=cd.get("ai_generated_fraction_note"),
        )
        db.add(cand_model)
        db.flush()
        created_models.append(cand_model)

        db.add(
            EvidenceReviewAuditModel(
                candidate_id=cand_model.id,
                previous_status="extracted",
                new_status="pending_review",
                actor_id=triggered_by or "system_extractor",
                comment=f"Extracted via {cand_model.extraction_method}; requires authorized human review.",
                snapshot_json={
                    "crop_name_raw": cand_model.crop_name_raw,
                    "candidate_fact_type": cand_model.candidate_fact_type,
                    "page_or_table_ref": cand_model.page_or_table_ref,
                    "source_licence": src.licence_status,
                },
            )
        )

    _flag_candidate_conflicts(db, created_models)
    src.ingestion_status = "ingested_pending_review"
    src.last_ingestion_error = None
    src.last_succeeded_at = datetime.utcnow()

    run_row.records_ingested = len(created_models)
    run_row.anomaly_count = len(warnings)
    run_row.status = "completed_with_warnings" if warnings else "completed"
    run_row.completed_at = datetime.utcnow()
    db.commit()

    return {
        "status": run_row.status,
        "source_key": source_key,
        "dataset_version_id": version_row.id,
        "document_id": doc_row.id,
        "ingestion_run_id": run_row.id,
        "content_sha256": sha256,
        "page_count": page_count,
        "ocr_pages_count": ocr_pages,
        "candidates_extracted": len(created_models),
        "warnings": warnings,
        "licence_status": src.licence_status,
    }


def ingest_official_source_url(
    db: Session,
    *,
    source_key: str,
    version_label: Optional[str] = None,
    publication_date: Optional[date] = None,
    edition: Optional[str] = None,
    triggered_by: Optional[str] = None,
    transport: Optional[httpx.BaseTransport] = None,
    ocr_client: Optional[OllamaOCRClient] = None,
) -> Dict[str, Any]:
    """Fetch an official allowlisted source URL and extract non-operative evidence candidates."""
    seed_official_evidence_sources(db)
    src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.source_key == source_key).first()
    if src is None:
        raise ControlledUrlIngestionError(f"Source '{source_key}' is not registered.")
    now = datetime.utcnow()
    src.last_attempted_at = now
    eff_rights = normalize_rights_status(getattr(src, "rights_status", None) or src.licence_status)
    if eff_rights in ("permission_denied", "expired") or (
        getattr(src, "rights_expiry_date", None) is not None and src.rights_expiry_date < date.today()
    ):
        raise ControlledUrlIngestionError(
            f"Rights gate blocked ingestion for '{source_key}': rights_status='{eff_rights}'."
        )
    if not src.source_url:
        raise ControlledUrlIngestionError(f"Source '{source_key}' does not have an official URL registered.")

    src.last_attempted_at = datetime.utcnow()
    try:
        raw_bytes, mime_type, final_url, status_code = _fetch_allowlisted_bytes(
            src.source_url,
            transport=transport,
        )
    except (AllowlistSecurityError, ControlledUrlIngestionError) as exc:
        msg = str(exc)
        src.last_ingestion_error = msg
        src.ingestion_status = "tls_verification_failed" if "CERTIFICATE_VERIFY_FAILED" in msg or "SSL" in msg else "url_ingestion_failed"
        if "CERTIFICATE_VERIFY_FAILED" in msg or "SSL" in msg:
            src.access_status = "unavailable"
        db.commit()
        raise
    inferred_name = final_url.rstrip("/").split("/")[-1].split("?")[0] or f"{source_key}.{'pdf' if 'pdf' in mime_type else 'html'}"
    if "." not in inferred_name:
        inferred_name += ".pdf" if "pdf" in mime_type else ".html"

    return ingest_official_source_bytes(
        db,
        source_key=source_key,
        raw_bytes=raw_bytes,
        filename=inferred_name,
        mime_type=mime_type,
        version_label=version_label,
        document_title=src.source_name,
        publication_date=publication_date,
        edition=edition,
        source_url=src.source_url,
        final_url=final_url,
        http_status_code=status_code,
        fetch_status="fetched_via_allowlisted_https",
        triggered_by=triggered_by,
        ocr_client=ocr_client,
    )
