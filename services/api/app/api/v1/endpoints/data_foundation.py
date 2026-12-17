"""Admin-authorized Phase 2 Agricultural Data Foundation ingestion, review, and readiness API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from shapely.geometry import Polygon
from sqlalchemy.orm import Session

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user, require_admin
from cropnet.services.api.app.models.data_foundation import (
    AgriculturalEvidenceCandidateModel,
    CanonicalCropIdentityModel,
    CropAliasMappingModel,
    DataIngestionRunModel,
    DatasetVersionModel,
    DataSourceRegistryModel,
    DataValidationIssueModel,
)
from cropnet.services.api.app.schemas.data_foundation import (
    CropAliasResolveRequest,
    DataReadinessResponse,
    DatasetVersionResponse,
    DataSourceCreateRequest,
    DataSourceResponse,
    EvidenceCandidateResponse,
    EvidenceReviewActionRequest,
    ProviderCaptureRequest,
    ValidationIssueResponse,
)
from cropnet.services.api.app.services.data_foundation.adapters import AdapterValidationError
from cropnet.services.api.app.services.data_foundation.apy_ingestor import (
    ApyIngestionError,
    DEFAULT_APY_CSV_PATH,
    ingest_apy_dataset,
)
from cropnet.services.api.app.services.data_foundation.crop_aliases import ensure_canonical_crops_seeded
from cropnet.services.api.app.services.data_foundation.provider_integration import (
    capture_soil_provider_metadata_and_snapshot,
    normalize_climate_observation,
)
from cropnet.services.api.app.services.data_foundation.readiness import compute_data_readiness_report
from cropnet.services.api.app.services.data_foundation.university_evidence import (
    EvidencePipelineError,
    ensure_default_institutional_sources,
    ingest_university_or_icar_publication,
    transition_evidence_status,
)

router = APIRouter()


def _verify_source_ownership_or_admin(source: DataSourceRegistryModel, current_user: CurrentUser) -> None:
    if source.ownership_user_id and source.ownership_user_id != str(current_user.user_id) and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not own this registered data source.",
        )


@router.get("/readiness", response_model=DataReadinessResponse)
async def get_data_readiness(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Report available, missing, stale, restricted, and pending-review datasets by subject and geography."""
    return DataReadinessResponse(**compute_data_readiness_report(db))


@router.get("/sources", response_model=List[DataSourceResponse])
async def list_data_sources(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """List registered agricultural data sources and licence/access statuses (admin only)."""
    ensure_default_institutional_sources(db)
    return db.query(DataSourceRegistryModel).order_by(DataSourceRegistryModel.source_key).all()


@router.post("/sources", response_model=DataSourceResponse, status_code=status.HTTP_201_CREATED)
async def register_data_source(
    payload: DataSourceCreateRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Register a new agricultural data source with explicit licence, attribution, and access status."""
    existing = (
        db.query(DataSourceRegistryModel)
        .filter(DataSourceRegistryModel.source_key == payload.source_key.strip())
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source '{payload.source_key}' is already registered.",
        )
    src = DataSourceRegistryModel(
        source_key=payload.source_key.strip(),
        source_name=payload.source_name.strip(),
        publisher=payload.publisher.strip(),
        source_category=payload.source_category.strip(),
        institution_type=payload.institution_type.strip(),
        source_url=payload.source_url,
        geographic_coverage=payload.geographic_coverage.strip(),
        temporal_resolution=payload.temporal_resolution,
        spatial_resolution=payload.spatial_resolution,
        units_metadata=payload.units_metadata,
        licence_name=payload.licence_name.strip(),
        licence_url=payload.licence_url,
        attribution_requirement=payload.attribution_requirement,
        redistribution_allowed=payload.redistribution_allowed,
        licence_status=payload.licence_status,
        access_status=payload.access_status,
        ownership_user_id=str(current_user.user_id),
        notes=payload.notes,
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


@router.get("/sources/{source_key}/versions", response_model=List[DatasetVersionResponse])
async def list_source_versions(
    source_key: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.source_key == source_key).first()
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Source '{source_key}' not found.")
    _verify_source_ownership_or_admin(src, current_user)
    return (
        db.query(DatasetVersionModel)
        .filter(DatasetVersionModel.source_id == src.id)
        .order_by(DatasetVersionModel.created_at.desc())
        .all()
    )


@router.post("/apy/ingest-canonical")
async def ingest_canonical_apy_baseline(
    version_label: str = Query("1997-2019-canonical"),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Ingest bundled `maharashtra_apy_canonical.csv` idempotently into normalized APY statistics."""
    if not DEFAULT_APY_CSV_PATH.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Canonical APY CSV missing at {DEFAULT_APY_CSV_PATH}",
        )
    raw_bytes = DEFAULT_APY_CSV_PATH.read_bytes()
    try:
        summary = ingest_apy_dataset(
            db,
            raw_bytes=raw_bytes,
            filename="maharashtra_apy_canonical.csv",
            version_label=version_label,
            dataset_title="Maharashtra District-Season-Crop-Year APY Canonical Dataset (1997-2019)",
            source_key="des_apy_maharashtra",
            triggered_by=str(current_user.user_id),
            source_last_updated=date(2019, 12, 31),
        )
    except (ApyIngestionError, AdapterValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return summary.__dict__


@router.post("/apy/upload", status_code=status.HTTP_201_CREATED)
async def upload_and_ingest_apy_export(
    file: UploadFile = File(...),
    version_label: str = Form(...),
    dataset_title: str = Form(...),
    source_key: str = Form("des_apy_maharashtra"),
    source_period: Optional[str] = Form(None),
    source_last_updated: Optional[date] = Form(None),
    area_unit: str = Form("hectare"),
    production_unit: str = Form("tonne"),
    yield_unit: str = Form("tonne/hectare"),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Upload and idempotently ingest an official DES APY CSV, XLSX, or JSON export (admin only)."""
    raw_bytes = await file.read()
    try:
        summary = ingest_apy_dataset(
            db,
            raw_bytes=raw_bytes,
            filename=file.filename or "apy_export.csv",
            version_label=version_label.strip(),
            dataset_title=dataset_title.strip(),
            source_key=source_key.strip(),
            triggered_by=str(current_user.user_id),
            source_period=source_period,
            source_last_updated=source_last_updated,
            area_unit=area_unit,
            production_unit=production_unit,
            yield_unit=yield_unit,
        )
    except (ApyIngestionError, AdapterValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return summary.__dict__


@router.post("/publications/ingest", status_code=status.HTTP_201_CREATED)
async def upload_and_extract_publication(
    file: UploadFile = File(...),
    source_key: str = Form(...),
    version_label: str = Form(...),
    document_title: str = Form(...),
    publisher_institution: str = Form(...),
    publication_date: Optional[date] = Form(None),
    edition: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Upload MPKV/PDKV/VNMKV/BSKKV/ICAR PDF/CSV/XLSX/JSON and extract non-operative review candidates."""
    raw_bytes = await file.read()
    try:
        summary = ingest_university_or_icar_publication(
            db,
            source_key=source_key.strip(),
            version_label=version_label.strip(),
            document_title=document_title.strip(),
            publisher_institution=publisher_institution.strip(),
            raw_bytes=raw_bytes,
            filename=file.filename or "publication.pdf",
            mime_type=file.content_type or "application/pdf",
            publication_date=publication_date,
            edition=edition,
            triggered_by=str(current_user.user_id),
        )
    except (EvidencePipelineError, AdapterValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return summary.__dict__


@router.get("/versions/{version_id}/issues", response_model=List[ValidationIssueResponse])
async def list_version_validation_issues(
    version_id: str,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return (
        db.query(DataValidationIssueModel)
        .filter(DataValidationIssueModel.dataset_version_id == version_id)
        .limit(limit)
        .all()
    )


@router.get("/versions/{version_id}/runs")
async def list_version_runs(
    version_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    runs = (
        db.query(DataIngestionRunModel)
        .filter(DataIngestionRunModel.dataset_version_id == version_id)
        .order_by(DataIngestionRunModel.started_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "adapter_name": r.adapter_name,
            "parser_version": r.parser_version,
            "status": r.status,
            "records_total": r.records_total,
            "records_ingested": r.records_ingested,
            "duplicate_count": r.duplicate_count,
            "anomaly_count": r.anomaly_count,
            "started_at": r.started_at,
            "completed_at": r.completed_at,
        }
        for r in runs
    ]


@router.get("/evidence", response_model=List[EvidenceCandidateResponse])
async def list_evidence_candidates(
    review_status: Optional[str] = Query(None),
    canonical_crop_code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    q = db.query(AgriculturalEvidenceCandidateModel)
    if review_status:
        q = q.filter(AgriculturalEvidenceCandidateModel.review_status == review_status)
    if canonical_crop_code:
        q = q.filter(AgriculturalEvidenceCandidateModel.canonical_crop_code == canonical_crop_code)
    return q.order_by(AgriculturalEvidenceCandidateModel.created_at.desc()).limit(200).all()


@router.post("/evidence/{candidate_id}/review", response_model=EvidenceCandidateResponse)
async def review_evidence_candidate(
    candidate_id: str,
    payload: EvidenceReviewActionRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Authorized reviewer endpoint to approve, reject, or supersede extracted agronomic candidates."""
    try:
        return transition_evidence_status(
            db,
            candidate_id=candidate_id,
            target_status=payload.target_status.strip(),
            reviewer_id=str(current_user.user_id),
            reviewer_email=current_user.email,
            comment=payload.comment,
            superseded_by_id=payload.superseded_by_id,
            reviewed_zone_code=payload.reviewed_zone_code,
            reviewed_canonical_crop_code=payload.reviewed_canonical_crop_code,
        )
    except EvidencePipelineError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/aliases")
async def list_crop_aliases(
    mapping_status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    ensure_canonical_crops_seeded(db)
    q = db.query(CropAliasMappingModel)
    if mapping_status:
        q = q.filter(CropAliasMappingModel.mapping_status == mapping_status)
    rows = q.limit(300).all()
    return [
        {
            "id": r.id,
            "raw_name": r.raw_name,
            "normalized_name": r.normalized_name,
            "language": r.language,
            "script": r.script,
            "mapping_status": r.mapping_status,
            "candidate_crop_codes": r.candidate_crop_codes_json,
            "canonical_crop_id": r.canonical_crop_id,
        }
        for r in rows
    ]


@router.post("/aliases/{alias_id}/resolve")
async def resolve_ambiguous_crop_alias(
    alias_id: str,
    payload: CropAliasResolveRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    alias = db.query(CropAliasMappingModel).filter(CropAliasMappingModel.id == alias_id).first()
    if alias is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alias not found.")
    crop = (
        db.query(CanonicalCropIdentityModel)
        .filter(CanonicalCropIdentityModel.canonical_code == payload.canonical_crop_code.strip())
        .first()
    )
    if crop is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Canonical crop code not found.")
    alias.canonical_crop_id = crop.id
    alias.mapping_status = "approved"
    alias.reviewed_by = str(current_user.user_id)
    alias.reviewed_at = datetime.utcnow()
    alias.notes = payload.notes
    db.commit()
    return {"id": alias.id, "mapping_status": alias.mapping_status, "canonical_crop_code": crop.canonical_code}


@router.post("/providers/soil/capture")
async def capture_soil_provider_metadata(
    payload: ProviderCaptureRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    eps = 0.002
    poly = Polygon(
        [
            (payload.longitude - eps, payload.latitude - eps),
            (payload.longitude + eps, payload.latitude - eps),
            (payload.longitude + eps, payload.latitude + eps),
            (payload.longitude - eps, payload.latitude + eps),
            (payload.longitude - eps, payload.latitude - eps),
        ]
    )
    return capture_soil_provider_metadata_and_snapshot(
        db,
        geographic_key=payload.district_name or f"{payload.latitude:.4f},{payload.longitude:.4f}",
        polygon=poly,
        query_soilgrids=payload.query_live,
    )


@router.post("/providers/climate/capture")
async def capture_climate_provider_observation(
    payload: ProviderCaptureRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    return normalize_climate_observation(
        db,
        latitude=payload.latitude,
        longitude=payload.longitude,
        district_name=payload.district_name,
        query_nasa_power=payload.query_live,
        query_openweather=payload.query_live,
    )
