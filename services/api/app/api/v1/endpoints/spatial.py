"""Spatial intelligence, boundary lookup, multi-zone intersection, and versioned ingestion endpoints."""

from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from cropnet.services.api.app.api.v1.endpoints.farms import _get_farm_and_verify_owner
from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user, require_admin
from cropnet.services.api.app.models.geospatial import AgroClimaticZoneModel, SpatialDatasetRegistryModel
from cropnet.services.api.app.schemas.geospatial import (
    AdminBoundarySearchResponse,
    AgroClimaticZoneCatalogItem,
    AgroClimaticZoneCatalogResponse,
    DatasetIngestResponse,
    DatasetSummarySchema,
    FarmSpatialAnalysisResponse,
    SpatialAnalyzeRequest,
)
from cropnet.services.api.app.services.geospatial.constants import MAHARASHTRA_AGRO_CLIMATIC_ZONES
from cropnet.services.api.app.services.geospatial.geometry import (
    GeometryValidationError,
    resolve_area_provenance,
    validate_geojson_geometry,
)
from cropnet.services.api.app.services.geospatial.ingestion import (
    DatasetProvenanceInput,
    SpatialIngestionError,
    ingest_spatial_dataset,
)
from cropnet.services.api.app.services.geospatial.spatial_lookup import (
    analyze_farm_spatial_context,
    search_verified_admin_boundaries,
)

router = APIRouter()


@router.get("/agro-climatic-zones/catalog", response_model=AgroClimaticZoneCatalogResponse)
async def get_agro_climatic_zone_catalog(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Return canonical 9 Maharashtra Agro-Climatic Zones and whether verified polygons exist in PostGIS."""
    loaded_codes = {
        row[0]
        for row in db.query(AgroClimaticZoneModel.zone_code)
        .filter(AgroClimaticZoneModel.is_verified.is_(True))
        .distinct()
        .all()
    }
    items = [
        AgroClimaticZoneCatalogItem(
            code=spec.code,
            name=spec.name,
            label=spec.label,
            loaded_in_db=spec.code in loaded_codes,
        )
        for spec in MAHARASHTRA_AGRO_CLIMATIC_ZONES
    ]
    has_coverage = len(loaded_codes) > 0
    return AgroClimaticZoneCatalogResponse(
        zones=items,
        verified_polygon_coverage_loaded=has_coverage,
        note=(
            None
            if has_coverage
            else "No verified Maharashtra agro-climatic zone vector polygons are currently loaded."
        ),
    )


@router.get("/datasets", response_model=List[DatasetSummarySchema])
async def list_spatial_datasets(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """List registered spatial vector datasets with provenance and licence metadata."""
    rows = db.query(SpatialDatasetRegistryModel).order_by(SpatialDatasetRegistryModel.ingested_at.desc()).all()
    return [
        DatasetSummarySchema(
            dataset_id=r.id,
            dataset_key=r.dataset_key,
            layer_type=r.layer_type,
            dataset_name=r.dataset_name,
            dataset_version=r.dataset_version,
            source_organization=r.source_organization,
            source_url=r.source_url,
            source_format=r.source_format,
            source_crs=r.source_crs,
            normalized_crs=r.normalized_crs,
            publication_date=r.publication_date,
            effective_date=r.effective_date,
            licence_name=r.licence_name,
            licence_url=r.licence_url,
            attribution_text=r.attribution_text,
            is_authoritative=r.is_authoritative,
            feature_count=r.feature_count,
            content_sha256=r.content_sha256,
            ingested_at=r.ingested_at,
        )
        for r in rows
    ]


@router.post("/datasets/ingest", response_model=DatasetIngestResponse, status_code=status.HTTP_201_CREATED)
async def ingest_spatial_dataset_endpoint(
    file: UploadFile = File(...),
    dataset_key: str = Form(...),
    layer_type: str = Form(...),
    dataset_name: str = Form(...),
    dataset_version: str = Form(...),
    source_organization: str = Form(...),
    licence_name: str = Form(...),
    source_url: Optional[str] = Form(None),
    licence_url: Optional[str] = Form(None),
    attribution_text: Optional[str] = Form(None),
    publication_date: Optional[date] = Form(None),
    effective_date: Optional[date] = Form(None),
    admin_level: Optional[str] = Form(None),
    attribute_mapping_json: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(require_admin),
):
    """Admin-only versioned ingestion for authoritative boundary, agro-climatic zone, and soil datasets."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded spatial file is empty.")

    attribute_mapping: Optional[Dict[str, str]] = None
    if attribute_mapping_json:
        try:
            parsed = json.loads(attribute_mapping_json)
            if not isinstance(parsed, dict):
                raise ValueError("attribute_mapping_json must be a JSON object")
            attribute_mapping = {str(k): str(v) for k, v in parsed.items()}
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid attribute_mapping_json: {exc}",
            ) from exc

    provenance = DatasetProvenanceInput(
        dataset_key=dataset_key.strip(),
        layer_type=layer_type.strip(),
        dataset_name=dataset_name.strip(),
        dataset_version=dataset_version.strip(),
        source_organization=source_organization.strip(),
        licence_name=licence_name.strip(),
        source_url=source_url,
        licence_url=licence_url,
        attribution_text=attribution_text,
        publication_date=publication_date,
        effective_date=effective_date,
        is_authoritative=True,
        ingested_by=str(current_user.user_id),
        admin_level=admin_level,
        attribute_mapping=attribute_mapping,
    )

    try:
        result = ingest_spatial_dataset(
            db,
            raw_bytes=raw_bytes,
            filename=file.filename or "dataset.geojson",
            provenance=provenance,
        )
    except SpatialIngestionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return DatasetIngestResponse(
        dataset_id=result.dataset_id,
        dataset_key=result.dataset_key,
        layer_type=result.layer_type,
        dataset_version=result.dataset_version,
        source_format=result.source_format,
        source_crs=result.source_crs,
        normalized_crs=result.normalized_crs,
        feature_count=result.feature_count,
        content_sha256=result.content_sha256,
        status=result.status,
    )


@router.get("/boundaries/search", response_model=AdminBoundarySearchResponse)
async def search_boundaries(
    q: str = Query("", description="Village, taluka, or district name substring"),
    admin_level: Optional[str] = Query(None, description="state, district, taluka, or village"),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Search verified Maharashtra administrative boundaries without fabricated fallback lists."""
    res = search_verified_admin_boundaries(db, query=q, admin_level=admin_level, limit=limit)
    return AdminBoundarySearchResponse(**res)


@router.post("/analyze", response_model=FarmSpatialAnalysisResponse)
async def analyze_ad_hoc_geometry(
    payload: SpatialAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Validate WGS84 geometry and return administrative lookup, zone intersections, and soil coverage."""
    try:
        validated = validate_geojson_geometry(payload.geometry.model_dump())
    except GeometryValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message) from exc

    area_prov = resolve_area_provenance(
        geometry_type=validated.geometry_type,
        calculated_area_hectares=validated.calculated_area_hectares,
        calculated_area_acres=validated.calculated_area_acres,
    )
    analysis = analyze_farm_spatial_context(
        db,
        validated,
        include_live_raster=payload.include_live_raster,
    )
    return FarmSpatialAnalysisResponse(
        farm_id=None,
        calculated_area_hectares=area_prov.calculated_area_hectares,
        calculated_area_acres=area_prov.calculated_area_acres,
        declared_area_hectares=area_prov.declared_area_hectares,
        declared_area_acres=area_prov.declared_area_acres,
        area_provenance=area_prov.area_provenance,
        **analysis,
    )


@router.get("/farms/{farm_id}", response_model=FarmSpatialAnalysisResponse)
async def get_farm_spatial_analysis(
    farm_id: uuid.UUID,
    include_live_raster: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Authoritative spatial analysis for an owned farm (owner-enforced)."""
    farm = _get_farm_and_verify_owner(farm_id, current_user, db)
    try:
        validated = validate_geojson_geometry(farm["geometry"])
    except GeometryValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Stored farm geometry failed validation: {exc.message}",
        ) from exc

    area_prov = resolve_area_provenance(
        geometry_type=validated.geometry_type,
        calculated_area_hectares=validated.calculated_area_hectares,
        calculated_area_acres=validated.calculated_area_acres,
        declared_area_hectares=farm.get("declared_area_hectares"),
        declared_area_acres=farm.get("declared_area_acres"),
    )
    analysis = analyze_farm_spatial_context(
        db,
        validated,
        include_live_raster=include_live_raster,
    )
    return FarmSpatialAnalysisResponse(
        farm_id=str(farm_id),
        calculated_area_hectares=area_prov.calculated_area_hectares,
        calculated_area_acres=area_prov.calculated_area_acres,
        declared_area_hectares=area_prov.declared_area_hectares,
        declared_area_acres=area_prov.declared_area_acres,
        area_provenance=area_prov.area_provenance,
        **analysis,
    )
