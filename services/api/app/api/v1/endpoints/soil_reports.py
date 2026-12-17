"""
FastAPI REST Endpoints for Soil Laboratory Report Lifecycle Management.

Prefix: /api/v1/farms/{farm_id}/soil-reports
Enforces:
- Supabase Bearer Authentication & Farm Ownership Verification
- Supported file types: PDF, JPEG, PNG (max 15MB)
- Storage in private Supabase bucket `soil-reports` with HMAC signed URLs
- Full measurement extraction review, farmer correction, and confirmation workflows
- Strict document streaming without public storage URL exposure
"""
import uuid
import hashlib
import logging
from datetime import datetime
from typing import Any, Optional, List
from fastapi import (
    APIRouter, Depends, UploadFile, File, Form, HTTPException, status, Query, Response, BackgroundTasks
)
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

try:
    from cropnet.services.api.app.core.database import get_db
    from cropnet.services.api.app.core.security import get_current_user, CurrentUser
    from cropnet.services.api.app.api.v1.endpoints.farms import _get_farm_and_verify_owner
    from cropnet.services.api.app.models.soil_reports import SoilTestReportModel, SoilMeasurementModel
    from cropnet.services.api.app.services.soil_report_storage import soil_report_storage
    from cropnet.services.api.app.services.soil_ocr.extractor import DocumentExtractionPipeline
    from cropnet.services.api.app.services.soil_ocr.models import ReportExtractionStatus
    from cropnet.services.api.app.services.soil_ocr.safeguards import AGRONOMIC_BOUNDARIES
    from cropnet.services.api.app.schemas.soil_reports import (
        ExtractionStatus,
        ReviewStatus,
        MeasurementVerificationStatus,
        CANONICAL_SOIL_PARAMETERS,
        SoilReportSummary,
        SoilReportDetail,
        SoilMeasurementItem,
        SoilMeasurementCorrectionRequest,
        SoilReportConfirmRequest,
        SoilReportConfirmResponse,
        SignedUrlResponse,
    )
except ImportError:
    from ...core.database import get_db
    from ...core.security import get_current_user, CurrentUser
    from .farms import _get_farm_and_verify_owner
    from ...models.soil_reports import SoilTestReportModel, SoilMeasurementModel
    from ...services.soil_report_storage import soil_report_storage
    from ...services.soil_ocr.extractor import DocumentExtractionPipeline
    from ...services.soil_ocr.models import ReportExtractionStatus
    from ...schemas.soil_reports import (
        ExtractionStatus,
        ReviewStatus,
        MeasurementVerificationStatus,
        CANONICAL_SOIL_PARAMETERS,
        SoilReportSummary,
        SoilReportDetail,
        SoilMeasurementItem,
        SoilMeasurementCorrectionRequest,
        SoilReportConfirmRequest,
        SoilReportConfirmResponse,
        SignedUrlResponse,
    )

router = APIRouter(prefix="/farms/{farm_id}/soil-reports", tags=["Soil Reports"])

MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024  # 15 Megabytes
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
ALLOWED_MIME_TYPES = {"application/pdf", "image/jpeg", "image/png"}


def _parse_optional_date(val: Optional[str]) -> Optional[datetime]:
    """Safely parse ISO date strings."""
    if not val:
        return None
    try:
        clean = val.strip()
        if "T" in clean:
            return datetime.fromisoformat(clean)
        return datetime.strptime(clean, "%Y-%m-%d")
    except Exception:
        return None


def _model_to_measurement_item(m: SoilMeasurementModel) -> SoilMeasurementItem:
    ref = m.lab_reference_range or {}
    sample_id = ref.get("sample_id") if isinstance(ref, dict) else None
    sample_designation = ref.get("sample_designation") if isinstance(ref, dict) else None
    area_type = ref.get("area_type") if isinstance(ref, dict) else None

    param_meta = CANONICAL_SOIL_PARAMETERS.get(m.parameter_key, {})
    disp_name = param_meta.get("display_name", m.original_parameter_name)

    val = m.farmer_corrected_value if m.farmer_corrected_value is not None else (
        m.normalized_value if m.normalized_value is not None else m.original_value
    )
    unit_str = m.normalized_unit or m.original_unit or ""
    is_verified = (m.verification_status == MeasurementVerificationStatus.FARMER_CONFIRMED.value)

    return SoilMeasurementItem(
        id=uuid.UUID(m.id),
        report_id=uuid.UUID(m.report_id),
        farm_id=uuid.UUID(m.farm_id),
        parameter_key=m.parameter_key,
        parameter_category=m.parameter_category,
        original_parameter_name=m.original_parameter_name,
        display_name=disp_name,
        original_value=m.original_value,
        original_value_text=m.original_value_text,
        original_unit=m.original_unit,
        normalized_value=m.normalized_value,
        normalized_unit=m.normalized_unit,
        analytical_method=m.analytical_method,
        lab_reference_range=m.lab_reference_range,
        lab_rating=m.lab_rating,
        detection_limit=m.detection_limit,
        page_number=m.page_number,
        sample_id=sample_id,
        sample_designation=sample_designation,
        area_type=area_type,
        bounding_box=m.bounding_box,
        extraction_confidence=m.extraction_confidence,
        is_ambiguous=m.is_ambiguous,
        verification_status=MeasurementVerificationStatus(m.verification_status),
        farmer_corrected_value=m.farmer_corrected_value,
        farmer_notes=m.farmer_notes,
        # Cross-client compatibility aliases
        parameter_name=disp_name or m.original_parameter_name,
        numeric_value=val,
        unit=unit_str,
        confidence_score=m.extraction_confidence,
        verified=is_verified,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _model_to_report_summary(r: SoilTestReportModel) -> SoilReportSummary:
    measurements = r.measurements or []
    total = len(measurements)
    confirmed = sum(1 for m in measurements if m.verification_status == MeasurementVerificationStatus.FARMER_CONFIRMED.value)

    sample_dt = r.sample_collection_date or r.report_date
    sample_date_str = sample_dt.strftime("%Y-%m-%d") if sample_dt else None

    return SoilReportSummary(
        id=uuid.UUID(r.id),
        farm_id=uuid.UUID(r.farm_id),
        user_id=uuid.UUID(r.user_id),
        original_filename=r.original_filename,
        upload_timestamp=r.upload_timestamp,
        laboratory_name=r.laboratory_name,
        lab_number=r.lab_number,
        report_date=r.report_date,
        sample_collection_date=r.sample_collection_date,
        date_received=r.date_received,
        date_processed=r.date_processed,
        sample_depth_interval=r.sample_depth_interval,
        depth_provenance=r.depth_provenance or "UNKNOWN",
        sampling_point_name=r.sampling_point_name,
        extraction_status=ExtractionStatus(r.extraction_status),
        review_status=ReviewStatus(r.review_status),
        total_measurements=total,
        confirmed_measurements=confirmed,
        status=r.extraction_status,
        sample_date=sample_date_str,
        file_name=r.original_filename,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _model_to_report_detail(r: SoilTestReportModel, signed_url: Optional[str] = None) -> SoilReportDetail:
    summary = _model_to_report_summary(r)
    measurements = [_model_to_measurement_item(m) for m in (r.measurements or [])]

    return SoilReportDetail(
        **summary.model_dump(),
        storage_path=r.storage_path,
        file_size_bytes=r.file_size_bytes,
        mime_type=r.mime_type,
        file_hash_sha256=r.file_hash_sha256,
        sample_depth_min_cm=r.sample_depth_min_cm,
        sample_depth_max_cm=r.sample_depth_max_cm,
        sampling_point_latitude=r.sampling_point_latitude,
        sampling_point_longitude=r.sampling_point_longitude,
        extraction_error=r.extraction_error,
        reviewed_at=r.reviewed_at,
        confirmed_at=r.confirmed_at,
        signed_document_url=signed_url,
        measurements=measurements,
    )


def _execute_report_extraction(
    report: SoilTestReportModel,
    content: bytes,
    filename: str,
    content_type: Optional[str],
    db: Session
) -> None:
    """
    Execute OCR and structured measurement extraction on an uploaded report document.
    Updates report extraction_status to NEEDS_REVIEW (or FAILED if unparseable),
    persists raw extraction payload for audit trail, and inserts individual
    SoilMeasurementModel records with EXTRACTED_UNVERIFIED verification status.
    """
    try:
        pipeline = DocumentExtractionPipeline()
        result = pipeline.extract(
            file_bytes=content,
            filename=filename,
            mime_type=content_type
        )
        report.raw_extracted_payload = result.model_dump()

        if result.extraction_status == ReportExtractionStatus.FAILED.value:
            report.extraction_status = ExtractionStatus.FAILED.value
            report.extraction_error = "; ".join(result.warnings) if result.warnings else "Document extraction failed."
        else:
            # Propagate extracted metadata if not manually supplied
            if result.metadata.laboratory_name and not report.laboratory_name:
                report.laboratory_name = result.metadata.laboratory_name
            if result.metadata.lab_number and not report.lab_number:
                report.lab_number = result.metadata.lab_number
            if result.metadata.date_received and not report.date_received:
                report.date_received = _parse_optional_date(result.metadata.date_received)
            if result.metadata.date_processed and not report.date_processed:
                report.date_processed = _parse_optional_date(result.metadata.date_processed)
            if result.metadata.report_date and not report.report_date:
                report.report_date = _parse_optional_date(result.metadata.report_date)
            if result.metadata.collection_date and not report.sample_collection_date:
                report.sample_collection_date = _parse_optional_date(result.metadata.collection_date)
            if result.metadata.sample_depth:
                if not report.sample_depth_interval:
                    report.sample_depth_interval = result.metadata.sample_depth
                    report.depth_provenance = "LAB_REPORT"
            elif not report.sample_depth_interval:
                report.depth_provenance = "UNKNOWN"
            if result.metadata.sampling_point and not report.sampling_point_name:
                report.sampling_point_name = result.metadata.sampling_point

            # Insert extracted measurements
            for m in result.measurements:
                param_meta = CANONICAL_SOIL_PARAMETERS.get(m.parameter_key, {})
                cat = param_meta.get("category", "macronutrient")
                ref_dict = {}
                if m.reference_range:
                    ref_dict["range"] = m.reference_range
                if m.sample_id:
                    ref_dict["sample_id"] = m.sample_id
                if m.sample_designation:
                    ref_dict["sample_designation"] = m.sample_designation
                if m.area_type:
                    ref_dict["area_type"] = m.area_type

                lab_rating_val = m.laboratory_rating
                if not lab_rating_val and m.sample_designation:
                    lab_rating_val = f"{m.sample_designation} (Sample {m.sample_id or ''})".strip()

                meas = SoilMeasurementModel(
                    id=str(uuid.uuid4()),
                    report_id=report.id,
                    farm_id=report.farm_id,
                    parameter_key=m.parameter_key,
                    parameter_category=cat,
                    original_parameter_name=m.original_parameter_name,
                    original_value=m.original_value,
                    original_value_text=str(m.original_value) if m.original_value is not None else None,
                    original_unit=m.original_unit or "",
                    normalized_value=m.normalized_value,
                    normalized_unit=m.normalized_unit,
                    analytical_method=m.analytical_method,
                    lab_reference_range=ref_dict if ref_dict else None,
                    lab_rating=lab_rating_val,
                    detection_limit=None,
                    page_number=m.page_number or 1,
                    bounding_box=None,
                    extraction_confidence=m.ocr_confidence,
                    is_ambiguous=m.is_ambiguous,
                    verification_status=MeasurementVerificationStatus.EXTRACTED_UNVERIFIED.value,
                    farmer_notes=m.ambiguity_reason if m.is_ambiguous else None,
                )
                db.add(meas)

            report.extraction_status = ExtractionStatus.NEEDS_REVIEW.value
            report.review_status = ReviewStatus.NEEDS_REVIEW.value
            report.extraction_error = None
    except Exception as exc:
        logger.exception("Error executing OCR pipeline for report %s: %s", report.id, exc)
        report.extraction_status = ExtractionStatus.FAILED.value
        report.extraction_error = str(exc)


def _execute_background_ocr_task(
    report_id: str,
    content: bytes,
    filename: str,
    content_type: str,
    db_bind: Optional[Any] = None,
) -> None:
    """
    Background worker task executing OCR pipeline without reusing the request-scoped Session.
    Creates and closes an isolated task-local SQLAlchemy Session upon completion.
    """
    from sqlalchemy.orm import Session as _SASession, sessionmaker as _sessionmaker
    from sqlalchemy.engine import Engine as _SAEngine

    should_close_db = True
    if db_bind is not None:
        if isinstance(db_bind, _SAEngine):
            _TaskSession = _sessionmaker(autocommit=False, autoflush=False, bind=db_bind)
            db = _TaskSession()
        else:
            db = _SASession(bind=db_bind)
    else:
        try:
            from cropnet.services.api.app.core.database import SessionLocal
        except ImportError:
            from ...core.database import SessionLocal
        db = SessionLocal()

    try:
        report = db.query(SoilTestReportModel).filter(SoilTestReportModel.id == report_id).first()
        if not report:
            logger.error("Background OCR: report %s not found", report_id)
            return

        _execute_report_extraction(
            report=report,
            content=content,
            filename=filename,
            content_type=content_type,
            db=db
        )
        report.updated_at = datetime.utcnow()
        db.commit()
        logger.info("Background OCR pipeline completed successfully for report %s", report_id)
    except Exception as exc:
        db.rollback()
        logger.exception("Background OCR pipeline failed for report %s: %s", report_id, exc)
        try:
            report = db.query(SoilTestReportModel).filter(SoilTestReportModel.id == report_id).first()
            if report:
                report.extraction_status = ExtractionStatus.FAILED.value
                report.extraction_error = str(exc)
                report.updated_at = datetime.utcnow()
                db.commit()
        except Exception as save_exc:
            logger.error("Failed to persist FAILED status for report %s: %s", report_id, save_exc)
    finally:
        if should_close_db and db is not None:
            db.close()


@router.post("", response_model=SoilReportDetail, status_code=status.HTTP_201_CREATED)
@router.post("/upload", response_model=SoilReportDetail, status_code=status.HTTP_201_CREATED)
async def upload_soil_report(
    farm_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="Soil report document (PDF, JPEG, PNG, max 15MB)"),
    laboratory_name: Optional[str] = Form(None),
    lab_name: Optional[str] = Form(None),
    report_date: Optional[str] = Form(None),
    sample_collection_date: Optional[str] = Form(None),
    sample_depth_interval: Optional[str] = Form(None),
    depth_provenance: Optional[str] = Form(None),
    sampling_point_name: Optional[str] = Form(None),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Upload a laboratory soil test report for an authenticated user's farm.
    Validates ownership, file format, and size limit before storing in private storage,
    then executes OCR structured extraction and inserts unverified measurements.
    """
    # 1. Enforce farm ownership
    _get_farm_and_verify_owner(farm_id, current_user, db)

    effective_lab_name = laboratory_name or lab_name

    # 2. Validate file format
    filename = file.filename or "unknown.pdf"
    dot_idx = filename.rfind(".")
    ext = filename[dot_idx:].lower() if dot_idx != -1 else ""

    content_type = file.content_type or ""
    # Normalize empty or generic octet-stream MIME types from web browsers based on extension
    if not content_type or content_type == "application/octet-stream":
        if ext == ".pdf":
            content_type = "application/pdf"
        elif ext in {".jpg", ".jpeg"}:
            content_type = "image/jpeg"
        elif ext == ".png":
            content_type = "image/png"

    if ext not in ALLOWED_EXTENSIONS or (content_type and content_type not in ALLOWED_MIME_TYPES):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{filename}'. Only PDF, JPEG, and PNG documents are allowed."
        )

    # 3. Read content and validate size limit (max 15MB)
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File size exceeds maximum allowed limit of 15MB (received {len(content)} bytes)."
        )

    if len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty."
        )

    # Validate file magic bytes / signature to prevent extension spoofing
    if ext == ".pdf" and not (content.startswith(b"%PDF") or b"%PDF" in content[:1024]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PDF document: file content does not match PDF signature."
        )
    elif ext in {".jpg", ".jpeg"} and not content.startswith(b"\xFF\xD8\xFF"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JPEG image: file content does not match JPEG signature."
        )
    elif ext == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PNG image: file content does not match PNG signature."
        )

    # 4. Generate report ID & SHA256
    report_id = str(uuid.uuid4())
    file_hash = hashlib.sha256(content).hexdigest()

    # 5. Upload to private storage
    storage_path = soil_report_storage.upload_file(
        farm_id=str(farm_id),
        report_id=report_id,
        filename=filename,
        content=content,
        content_type=content_type or "application/pdf"
    )

    # Clean depth & provenance
    clean_depth = sample_depth_interval.strip() if sample_depth_interval else None
    if clean_depth and clean_depth.lower() in {"not specified", "none", "null", ""}:
        clean_depth = None

    prov = (depth_provenance or "FARMER_PROVIDED") if clean_depth else "UNKNOWN"

    # 6. Persist initial record to database
    report = SoilTestReportModel(
        id=report_id,
        user_id=str(current_user.user_id),
        farm_id=str(farm_id),
        original_filename=filename,
        storage_path=storage_path,
        file_size_bytes=len(content),
        mime_type=content_type or "application/pdf",
        file_hash_sha256=file_hash,
        upload_timestamp=datetime.utcnow(),
        laboratory_name=effective_lab_name,
        report_date=_parse_optional_date(report_date),
        sample_collection_date=_parse_optional_date(sample_collection_date),
        sample_depth_interval=clean_depth,
        depth_provenance=prov,
        sampling_point_name=sampling_point_name,
        extraction_status=ExtractionStatus.PROCESSING.value,
        review_status=ReviewStatus.NEEDS_REVIEW.value,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    # 7. Generate time-limited signed URL
    signed_url = soil_report_storage.generate_signed_url(
        storage_path=storage_path,
        farm_id=str(farm_id),
        report_id=report_id
    )

    # 8. Snapshot response detail in PROCESSING status for immediate return (<200ms)
    response_detail = _model_to_report_detail(report, signed_url)

    # 9. Enqueue bounded background OCR extraction (pass engine/bind, NEVER request-scoped db Session)
    background_tasks.add_task(
        _execute_background_ocr_task,
        report_id=report_id,
        content=content,
        filename=filename,
        content_type=content_type,
        db_bind=db.get_bind(),
    )

    return response_detail


@router.get("", response_model=List[SoilReportSummary])
async def list_soil_reports(
    farm_id: uuid.UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    extraction_status: Optional[str] = Query(None),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    List all uploaded laboratory soil reports for the authenticated user's farm.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    query = db.query(SoilTestReportModel).filter(SoilTestReportModel.farm_id == str(farm_id))
    if extraction_status:
        query = query.filter(SoilTestReportModel.extraction_status == extraction_status)

    reports = query.order_by(SoilTestReportModel.upload_timestamp.desc()).offset(skip).limit(limit).all()
    return [_model_to_report_summary(r) for r in reports]


@router.get("/{report_id}", response_model=SoilReportDetail)
async def get_soil_report_detail(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Retrieve metadata, extracted measurements, and signed document URL for a specific report.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    report = db.query(SoilTestReportModel).filter(
        SoilTestReportModel.id == str(report_id),
        SoilTestReportModel.farm_id == str(farm_id)
    ).first()

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Soil report {report_id} not found for farm {farm_id}"
        )

    signed_url = soil_report_storage.generate_signed_url(
        storage_path=report.storage_path,
        farm_id=str(farm_id),
        report_id=str(report_id)
    )

    return _model_to_report_detail(report, signed_url)


@router.get("/{report_id}/measurements", response_model=List[SoilMeasurementItem])
async def get_soil_report_measurements(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    verification_status: Optional[str] = Query(None),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Retrieve all individual parameter measurements extracted from a report.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    report = db.query(SoilTestReportModel).filter(
        SoilTestReportModel.id == str(report_id),
        SoilTestReportModel.farm_id == str(farm_id)
    ).first()

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Soil report {report_id} not found"
        )

    query = db.query(SoilMeasurementModel).filter(
        SoilMeasurementModel.report_id == str(report_id),
        SoilMeasurementModel.farm_id == str(farm_id)
    )
    if verification_status:
        query = query.filter(SoilMeasurementModel.verification_status == verification_status)

    measurements = query.order_by(SoilMeasurementModel.created_at).all()
    return [_model_to_measurement_item(m) for m in measurements]


@router.patch("/{report_id}/measurements/{measurement_id}", response_model=SoilMeasurementItem)
@router.put("/{report_id}/measurements/{measurement_id}", response_model=SoilMeasurementItem)
async def correct_measurement(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    measurement_id: uuid.UUID,
    correction: SoilMeasurementCorrectionRequest,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Submit a farmer correction for an individual extracted measurement.
    Preserves original extraction history while updating farmer-reviewed value.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    measurement = db.query(SoilMeasurementModel).filter(
        SoilMeasurementModel.id == str(measurement_id),
        SoilMeasurementModel.report_id == str(report_id),
        SoilMeasurementModel.farm_id == str(farm_id)
    ).first()

    if not measurement:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Measurement {measurement_id} not found in report {report_id}"
        )

    # Apply farmer correction
    measurement.farmer_corrected_value = correction.corrected_value
    if correction.corrected_unit:
        measurement.normalized_unit = correction.corrected_unit
    if correction.farmer_notes:
        measurement.farmer_notes = correction.farmer_notes

    measurement.verification_status = MeasurementVerificationStatus.FARMER_CORRECTED.value
    measurement.updated_at = datetime.utcnow()

    # Mark report as partially reviewed if previously needs review
    report = db.query(SoilTestReportModel).filter(SoilTestReportModel.id == str(report_id)).first()
    if report and report.review_status == ReviewStatus.NEEDS_REVIEW.value:
        report.review_status = ReviewStatus.PARTIALLY_REVIEWED.value
        report.reviewed_at = datetime.utcnow()

    db.commit()
    db.refresh(measurement)

    # If report was already confirmed, resynchronize canonical profile
    if report and report.review_status == ReviewStatus.CONFIRMED.value:
        try:
            from cropnet.services.api.app.api.v1.endpoints.farms import synchronize_farm_soil_profile
            synchronize_farm_soil_profile(db, farm_id)
        except Exception as e:
            logger.warning("Could not synchronize farm profile after measurement update: %s", e)

    return _model_to_measurement_item(measurement)


@router.post("/{report_id}/confirm", response_model=SoilReportConfirmResponse)
async def confirm_soil_report(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    payload: Optional[SoilReportConfirmRequest] = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Farmer confirmation action. Confirms transcribed measurements and transitions
    the report review status to CONFIRMED.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    report = db.query(SoilTestReportModel).filter(
        SoilTestReportModel.id == str(report_id),
        SoilTestReportModel.farm_id == str(farm_id)
    ).first()

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Soil report {report_id} not found"
        )

    # Filter measurements to confirm
    query = db.query(SoilMeasurementModel).filter(
        SoilMeasurementModel.report_id == str(report_id),
        SoilMeasurementModel.farm_id == str(farm_id)
    )

    if payload and payload.measurement_ids:
        id_strs = [str(mid) for mid in payload.measurement_ids]
        query = query.filter(SoilMeasurementModel.id.in_(id_strs))

    measurements = query.all()
    now = datetime.utcnow()

    confirmed_count = 0
    for m in measurements:
        val = m.farmer_corrected_value if m.farmer_corrected_value is not None else (
            m.normalized_value if m.normalized_value is not None else m.original_value
        )
        bounds = AGRONOMIC_BOUNDARIES.get(m.parameter_key)
        if bounds and val is not None:
            min_v, max_v = bounds
            if val < min_v or val > max_v:
                logger.warning("Rejecting measurement %s with value %s outside valid range [%s, %s]", m.parameter_key, val, min_v, max_v)
                m.verification_status = MeasurementVerificationStatus.REJECTED_BY_FARMER.value
                m.farmer_notes = f"Automatically rejected: value {val} is outside plausible agronomic range ({min_v}–{max_v})."
                m.updated_at = now
                continue

        m.verification_status = MeasurementVerificationStatus.FARMER_CONFIRMED.value
        m.updated_at = now
        confirmed_count += 1

    report.review_status = ReviewStatus.CONFIRMED.value
    report.extraction_status = ExtractionStatus.CONFIRMED.value
    report.confirmed_at = now
    report.reviewed_at = now

    db.commit()

    # Re-synchronize canonical farm soil profile with confirmed laboratory measurements
    try:
        from cropnet.services.api.app.api.v1.endpoints.farms import synchronize_farm_soil_profile
        synchronize_farm_soil_profile(db, farm_id)
    except Exception as e:
        logger.warning("Could not synchronize farm profile after report confirmation: %s", e)

    return SoilReportConfirmResponse(
        report_id=report_id,
        status="confirmed",
        review_status=ReviewStatus.CONFIRMED,
        confirmed_measurement_count=confirmed_count,
        confirmed_at=now
    )


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_soil_report(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Remove or revoke a soil test report.
    Recalculates and updates the canonical soil profile using remaining valid evidence.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    report = db.query(SoilTestReportModel).filter(
        SoilTestReportModel.id == str(report_id),
        SoilTestReportModel.farm_id == str(farm_id)
    ).first()

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Soil report {report_id} not found"
        )

    db.query(SoilMeasurementModel).filter(SoilMeasurementModel.report_id == str(report_id)).delete()
    db.delete(report)
    db.commit()

    try:
        from cropnet.services.api.app.api.v1.endpoints.farms import synchronize_farm_soil_profile
        synchronize_farm_soil_profile(db, farm_id)
    except Exception as e:
        logger.warning("Could not synchronize farm profile after report deletion: %s", e)

    return None


@router.post("/{report_id}/reprocess", response_model=SoilReportDetail)
async def reprocess_soil_report(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Trigger document re-extraction for a report.
    Resets extraction status to PROCESSING and clears unconfirmed measurements.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    report = db.query(SoilTestReportModel).filter(
        SoilTestReportModel.id == str(report_id),
        SoilTestReportModel.farm_id == str(farm_id)
    ).first()

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Soil report {report_id} not found"
        )

    # Reset unconfirmed measurements
    db.query(SoilMeasurementModel).filter(
        SoilMeasurementModel.report_id == str(report_id),
        SoilMeasurementModel.verification_status == MeasurementVerificationStatus.EXTRACTED_UNVERIFIED.value
    ).delete(synchronize_session=False)

    report.extraction_error = None
    report.review_status = ReviewStatus.NEEDS_REVIEW.value
    report.updated_at = datetime.utcnow()

    # Re-run extraction pipeline using stored document
    try:
        doc_bytes, mime = soil_report_storage.get_file_bytes(report.storage_path)
        _execute_report_extraction(
            report=report,
            content=doc_bytes,
            filename=report.original_filename,
            content_type=mime or report.mime_type,
            db=db
        )
    except FileNotFoundError:
        # If document file is not present in storage (e.g. test mock), set to PROCESSING
        report.extraction_status = ExtractionStatus.PROCESSING.value

    db.commit()
    db.refresh(report)

    signed_url = soil_report_storage.generate_signed_url(
        storage_path=report.storage_path,
        farm_id=str(farm_id),
        report_id=str(report_id)
    )

    return _model_to_report_detail(report, signed_url)


@router.get("/{report_id}/document")
@router.get("/{report_id}/file")
async def stream_soil_report_document(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    redirect: bool = Query(False, description="Redirect to signed cloud storage URL if available"),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Stream the private soil report document or redirect to a time-limited signed URL.
    Validates farm ownership prior to granting document access.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    report = db.query(SoilTestReportModel).filter(
        SoilTestReportModel.id == str(report_id),
        SoilTestReportModel.farm_id == str(farm_id)
    ).first()

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Soil report {report_id} not found"
        )

    if redirect:
        signed_url = soil_report_storage.generate_signed_url(
            storage_path=report.storage_path,
            farm_id=str(farm_id),
            report_id=str(report_id)
        )
        if signed_url.startswith("http"):
            return RedirectResponse(url=signed_url)

    # Stream file bytes directly from private storage / local fallback
    try:
        content, mime_type = soil_report_storage.get_file_bytes(report.storage_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document content not found in private storage"
        )

    return Response(
        content=content,
        media_type=mime_type or report.mime_type or "application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{report.original_filename}"',
            "Cache-Control": "private, max-age=3600"
        }
    )


@router.get("/{report_id}/document-url", response_model=SignedUrlResponse)
async def get_document_signed_url(
    farm_id: uuid.UUID,
    report_id: uuid.UUID,
    expires_in_seconds: int = Query(3600, ge=60, le=86400),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Generate a fresh time-limited signed URL for private document download.
    """
    _get_farm_and_verify_owner(farm_id, current_user, db)

    report = db.query(SoilTestReportModel).filter(
        SoilTestReportModel.id == str(report_id),
        SoilTestReportModel.farm_id == str(farm_id)
    ).first()

    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Soil report {report_id} not found"
        )

    signed_url = soil_report_storage.generate_signed_url(
        storage_path=report.storage_path,
        farm_id=str(farm_id),
        report_id=str(report_id),
        expires_in_seconds=expires_in_seconds
    )

    return SignedUrlResponse(
        signed_url=signed_url,
        expires_in_seconds=expires_in_seconds
    )
