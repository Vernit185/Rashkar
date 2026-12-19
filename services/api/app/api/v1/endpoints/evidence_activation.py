"""Admin-authorized Phase 5A Agronomic Evidence Activation, URL Ingestion, Preview & Review API."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, require_admin
from cropnet.services.api.app.models.data_foundation import (
    DatasetVersionModel,
    DataSourceRegistryModel,
    SourceDocumentModel,
)
from cropnet.services.api.app.schemas.evidence_activation import (
    ActivationCandidateReviewRequest,
    OfficialUrlIngestRequest,
    SourceLicenceUpdateRequest,
    VidarbhaBatchRunRequest,
)
from cropnet.services.api.app.services.data_foundation.adapters import AdapterValidationError
from cropnet.services.api.app.services.evidence_activation.governance import (
    EvidenceActivationError,
    compute_activation_readiness,
    get_document_page_preview,
    list_activation_candidates,
    review_activation_candidate,
    update_source_licence_status,
)
from cropnet.services.api.app.services.evidence_activation.sources_catalog import (
    check_source_licence_eligibility,
    seed_official_evidence_sources,
)
from cropnet.services.api.app.services.evidence_activation.url_ingestor import (
    AllowlistSecurityError,
    ControlledUrlIngestionError,
    ingest_official_source_bytes,
    ingest_official_source_url,
)
from cropnet.services.api.app.services.evidence_activation.vidarbha_batch import (
    run_vidarbha_evidence_batch,
)

router = APIRouter()


@router.post("/sources/seed-official")
async def seed_official_sources(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    created = seed_official_evidence_sources(db)
    return {"created": created}


@router.get("/sources")
async def list_official_sources(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> List[Dict[str, Any]]:
    seed_official_evidence_sources(db)
    sources = db.query(DataSourceRegistryModel).order_by(DataSourceRegistryModel.source_key).all()
    out: List[Dict[str, Any]] = []
    for s in sources:
        ver_count = db.query(DatasetVersionModel).filter(DatasetVersionModel.source_id == s.id).count()
        elig_ok, elig_msg = check_source_licence_eligibility(s)
        out.append(
            {
                "id": s.id,
                "source_key": s.source_key,
                "source_name": s.source_name,
                "publisher": s.publisher,
                "source_category": s.source_category,
                "institution_type": s.institution_type,
                "source_url": s.source_url,
                "source_type": getattr(s, "source_type", None),
                "publication_year": getattr(s, "publication_year", None),
                "geographic_coverage": s.geographic_coverage,
                "temporal_resolution": s.temporal_resolution,
                "spatial_resolution": s.spatial_resolution,
                "licence_name": s.licence_name,
                "licence_status": s.licence_status,
                "access_status": s.access_status,
                "permitted_usage": getattr(s, "permitted_usage", None),
                "attribution_requirement": s.attribution_requirement,
                "redistribution_allowed": s.redistribution_allowed,
                "ingestion_status": getattr(s, "ingestion_status", "registered"),
                "language_code": getattr(s, "language_code", "en") or "en",
                "last_ingestion_error": getattr(s, "last_ingestion_error", None),
                "last_attempted_at": s.last_attempted_at.isoformat() if getattr(s, "last_attempted_at", None) else None,
                "last_succeeded_at": s.last_succeeded_at.isoformat() if getattr(s, "last_succeeded_at", None) else None,
                "operational_licence_eligible": elig_ok,
                "operational_licence_note": elig_msg,
                "versions_count": ver_count,
                "notes": s.notes,
            }
        )
    return out


@router.post("/sources/{source_key}/licence")
async def verify_source_licence(
    source_key: str,
    payload: SourceLicenceUpdateRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    try:
        src = update_source_licence_status(
            db,
            source_key=source_key,
            licence_status=payload.licence_status,
            permitted_usage=payload.permitted_usage,
            reviewer_id=str(current_user.user_id),
            reason=payload.reason,
        )
    except EvidenceActivationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "source_key": src.source_key,
        "licence_status": src.licence_status,
        "permitted_usage": getattr(src, "permitted_usage", None),
        "access_status": src.access_status,
    }


@router.post("/sources/{source_key}/ingest-url", status_code=status.HTTP_201_CREATED)
async def trigger_allowlisted_url_ingestion(
    source_key: str,
    payload: Optional[OfficialUrlIngestRequest] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    req = payload or OfficialUrlIngestRequest()
    try:
        return ingest_official_source_url(
            db,
            source_key=source_key,
            version_label=req.version_label,
            publication_date=req.publication_date,
            edition=req.edition,
            triggered_by=str(current_user.user_id),
        )
    except AllowlistSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ControlledUrlIngestionError, AdapterValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/sources/{source_key}/upload", status_code=status.HTTP_201_CREATED)
async def upload_official_publication_for_review(
    source_key: str,
    file: UploadFile = File(...),
    version_label: Optional[str] = Form(None),
    document_title: Optional[str] = Form(None),
    publication_date: Optional[date] = Form(None),
    edition: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    raw_bytes = await file.read()
    try:
        return ingest_official_source_bytes(
            db,
            source_key=source_key,
            raw_bytes=raw_bytes,
            filename=file.filename or "publication.pdf",
            mime_type=file.content_type or "application/pdf",
            version_label=version_label,
            document_title=document_title,
            publication_date=publication_date,
            edition=edition,
            fetch_status="admin_uploaded",
            triggered_by=str(current_user.user_id),
        )
    except (ControlledUrlIngestionError, AdapterValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/documents")
async def list_ingested_documents(
    source_key: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> List[Dict[str, Any]]:
    q = (
        db.query(SourceDocumentModel, DataSourceRegistryModel)
        .join(DataSourceRegistryModel, SourceDocumentModel.source_id == DataSourceRegistryModel.id)
    )
    if source_key:
        q = q.filter(DataSourceRegistryModel.source_key == source_key.strip())
    rows = q.order_by(SourceDocumentModel.created_at.desc()).limit(100).all()
    return [
        {
            "id": d.id,
            "dataset_version_id": d.dataset_version_id,
            "source_key": s.source_key,
            "source_url": getattr(d, "source_url", None) or s.source_url,
            "licence_status": s.licence_status,
            "document_title": d.document_title,
            "publisher_institution": d.publisher_institution,
            "filename": d.filename,
            "mime_type": d.mime_type,
            "content_sha256": d.content_sha256,
            "page_count": d.page_count,
            "ocr_pages_count": getattr(d, "ocr_pages_count", 0),
            "fetch_status": getattr(d, "fetch_status", None),
            "created_at": d.created_at.isoformat(),
        }
        for d, s in rows
    ]


@router.get("/documents/{document_id}/preview")
async def preview_document_pages(
    document_id: str,
    page_number: Optional[int] = Query(None, ge=1),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    try:
        return get_document_page_preview(db, document_id=document_id, page_number=page_number)
    except EvidenceActivationError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/candidates")
async def get_activation_candidates(
    crop: Optional[str] = Query(None),
    institution: Optional[str] = Query(None),
    source_key: Optional[str] = Query(None),
    district: Optional[str] = Query(None),
    zone_code: Optional[str] = Query(None),
    season: Optional[str] = Query(None),
    review_status: Optional[str] = Query(None),
    candidate_fact_type: Optional[str] = Query(None),
    evidence_category: Optional[str] = Query(None),
    language_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> List[Dict[str, Any]]:
    return list_activation_candidates(
        db,
        crop=crop,
        institution=institution,
        source_key=source_key,
        district=district,
        zone_code=zone_code,
        season=season,
        review_status=review_status,
        candidate_fact_type=candidate_fact_type,
        evidence_category=evidence_category,
        language_code=language_code,
    )


@router.post("/candidates/{candidate_id}/review")
async def review_activation_candidate_endpoint(
    candidate_id: str,
    payload: ActivationCandidateReviewRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    try:
        return review_activation_candidate(
            db,
            candidate_id=candidate_id,
            action=payload.action,
            reviewer_id=str(current_user.user_id),
            reviewer_email=current_user.email,
            reason=payload.reason,
            evidence_tier=payload.evidence_tier,
            is_hard_constraint=payload.is_hard_constraint,
            reviewed_canonical_crop_code=payload.reviewed_canonical_crop_code,
            reviewed_zone_code=payload.reviewed_zone_code,
            reviewed_district_applicability=payload.reviewed_district_applicability,
            reviewed_value_normalized=payload.reviewed_value_normalized,
            reviewed_unit=payload.reviewed_unit,
            reviewed_temporal_status=payload.reviewed_temporal_status,
        )
    except EvidenceActivationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/readiness")
async def get_activation_readiness(
    zone_code: Optional[str] = Query(None),
    district: Optional[str] = Query(None),
    target_year: int = Query(2026, ge=2020, le=2035),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    return compute_activation_readiness(
        db,
        zone_code=zone_code,
        district=district,
        target_year=target_year,
    )


@router.post("/vidarbha-batch/run", status_code=status.HTTP_200_OK)
async def execute_vidarbha_batch_ingestion(
    payload: Optional[VidarbhaBatchRunRequest] = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
) -> Dict[str, Any]:
    req = payload or VidarbhaBatchRunRequest()
    return run_vidarbha_evidence_batch(
        db,
        source_keys=req.source_keys,
        triggered_by=str(current_user.user_id),
        resume_failed_only=req.resume_failed_only,
    )
