"""Versioned, idempotent ingestion pipeline for authoritative Maharashtra spatial vector datasets."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import geopandas as gpd
from shapely.geometry import mapping
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.geospatial import (
    AdministrativeBoundaryModel,
    AgroClimaticZoneModel,
    SoilMappingUnitModel,
    SpatialDatasetRegistryModel,
)
from cropnet.services.api.app.services.geospatial.constants import (
    AGRO_CLIMATIC_ZONE_BY_CODE,
    WGS84_CRS,
)
from cropnet.services.api.app.services.geospatial.geometry import (
    GeometryValidationError,
    validate_geojson_geometry,
)

SUPPORTED_LAYER_TYPES = ("admin_boundary", "agro_climatic_zone", "soil_mapping_unit")
SUPPORTED_ADMIN_LEVELS = ("state", "district", "taluka", "village")
SUPPORTED_VECTOR_FORMATS = ("geojson", "gpkg", "shapefile")


class SpatialIngestionError(ValueError):
    """Raised when spatial dataset validation, CRS verification, or ingestion fails."""


@dataclass(frozen=True)
class DatasetProvenanceInput:
    dataset_key: str
    layer_type: str
    dataset_name: str
    dataset_version: str
    source_organization: str
    licence_name: str
    source_url: Optional[str] = None
    licence_url: Optional[str] = None
    attribution_text: Optional[str] = None
    publication_date: Optional[date] = None
    effective_date: Optional[date] = None
    is_authoritative: bool = True
    ingested_by: Optional[str] = None
    admin_level: Optional[str] = None
    attribute_mapping: Optional[Dict[str, str]] = None


@dataclass(frozen=True)
class IngestionResult:
    dataset_id: str
    dataset_key: str
    layer_type: str
    dataset_version: str
    source_format: str
    source_crs: str
    normalized_crs: str
    feature_count: int
    content_sha256: str
    status: str  # "ingested" | "already_ingested"


def _detect_format(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".geojson") or lower.endswith(".json"):
        return "geojson"
    if lower.endswith(".gpkg"):
        return "gpkg"
    if lower.endswith(".zip") or lower.endswith(".shp"):
        return "shapefile"
    raise SpatialIngestionError(
        f"Unsupported spatial file format '{filename}'. Supported formats: GeoJSON (.geojson/.json), GeoPackage (.gpkg), Shapefile (.zip/.shp)."
    )


def _read_geodataframe(raw_bytes: bytes, filename: str) -> Tuple[gpd.GeoDataFrame, str, str]:
    fmt = _detect_format(filename)
    if fmt == "geojson":
        try:
            payload = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise SpatialIngestionError(f"Invalid GeoJSON encoding: {exc}") from exc
        if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
            raise SpatialIngestionError("GeoJSON dataset must be a FeatureCollection.")
        if "crs" in payload and isinstance(payload["crs"], dict):
            # Reject explicit non-WGS84 named CRS without forcing ambiguous axis interpretation
            crs_name = (payload["crs"].get("properties") or {}).get("name")
            if crs_name:
                source_crs = str(crs_name)
            else:
                source_crs = WGS84_CRS
        else:
            source_crs = WGS84_CRS
        features = payload.get("features") or []
        if not isinstance(features, list) or len(features) == 0:
            raise SpatialIngestionError("Spatial dataset contains zero features.")
        try:
            gdf = gpd.GeoDataFrame.from_features(features, crs=source_crs)
        except Exception as exc:
            raise SpatialIngestionError(f"Could not parse GeoJSON features: {exc}") from exc
        return gdf, fmt, str(gdf.crs or source_crs)

    suffix = Path(filename).suffix.lower() or (".gpkg" if fmt == "gpkg" else ".zip")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / f"upload{suffix}"
        tmp_path.write_bytes(raw_bytes)
        read_target = f"zip://{tmp_path}" if suffix == ".zip" else str(tmp_path)
        try:
            gdf = gpd.read_file(read_target)
        except Exception as exc:
            raise SpatialIngestionError(f"Could not read {fmt} archive '{filename}': {exc}") from exc

    if gdf.empty:
        raise SpatialIngestionError("Spatial dataset contains zero features.")
    if gdf.crs is None:
        raise SpatialIngestionError(
            f"Spatial dataset '{filename}' has no CRS metadata. An explicit source CRS is required before EPSG:4326 normalization."
        )
    source_crs_str = str(gdf.crs)
    if source_crs_str.upper() != WGS84_CRS:
        try:
            gdf = gdf.to_crs(WGS84_CRS)
        except Exception as exc:
            raise SpatialIngestionError(f"Failed to reproject from '{source_crs_str}' to {WGS84_CRS}: {exc}") from exc
    return gdf, fmt, source_crs_str


def _pick_attr(row: Dict[str, Any], mapping_cfg: Optional[Dict[str, str]], canonical_key: str, aliases: Tuple[str, ...]) -> Any:
    if mapping_cfg and canonical_key in mapping_cfg:
        mapped_col = mapping_cfg[canonical_key]
        if mapped_col in row and row[mapped_col] not in (None, ""):
            return row[mapped_col]
    for key in (canonical_key, *aliases):
        if key in row and row[key] not in (None, ""):
            return row[key]
    return None


def _ensure_multipolygon_or_polygon_geojson(raw_geom: Any) -> Dict[str, Any]:
    validated = validate_geojson_geometry(mapping(raw_geom))
    if validated.geometry_type not in ("Polygon", "MultiPolygon"):
        raise GeometryValidationError(
            f"Boundary/zone/soil layer features must be Polygon or MultiPolygon, got '{validated.geometry_type}'."
        )
    return {
        "geojson": validated.geojson,
        "wkt": validated.wkt,
    }


def ingest_spatial_dataset(
    db: Session,
    *,
    raw_bytes: bytes,
    filename: str,
    provenance: DatasetProvenanceInput,
) -> IngestionResult:
    """Ingest and normalize a versioned vector dataset into EPSG:4326 with full provenance."""
    if provenance.layer_type not in SUPPORTED_LAYER_TYPES:
        raise SpatialIngestionError(
            f"Unsupported layer_type '{provenance.layer_type}'. Must be one of {SUPPORTED_LAYER_TYPES}."
        )
    if not provenance.is_authoritative:
        raise SpatialIngestionError(
            "Non-authoritative or synthetic datasets cannot be ingested into verified Maharashtra spatial layers."
        )
    if not provenance.source_organization.strip() or not provenance.licence_name.strip():
        raise SpatialIngestionError("Both source_organization and licence_name provenance metadata are required.")

    content_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    existing = (
        db.query(SpatialDatasetRegistryModel)
        .filter(SpatialDatasetRegistryModel.dataset_key == provenance.dataset_key)
        .first()
    )
    if existing is not None:
        if existing.content_sha256 == content_sha256 and existing.dataset_version == provenance.dataset_version:
            return IngestionResult(
                dataset_id=existing.id,
                dataset_key=existing.dataset_key,
                layer_type=existing.layer_type,
                dataset_version=existing.dataset_version,
                source_format=existing.source_format,
                source_crs=existing.source_crs,
                normalized_crs=existing.normalized_crs,
                feature_count=existing.feature_count,
                content_sha256=existing.content_sha256,
                status="already_ingested",
            )
        raise SpatialIngestionError(
            f"Dataset key '{provenance.dataset_key}' already exists with different content or version "
            f"('{existing.dataset_version}', sha256={existing.content_sha256[:12]}). "
            "Use a new versioned dataset_key for updated releases."
        )

    gdf, source_format, source_crs = _read_geodataframe(raw_bytes, filename)
    if str(gdf.crs or "").upper() != WGS84_CRS:
        try:
            gdf = gdf.to_crs(WGS84_CRS)
        except Exception as exc:
            raise SpatialIngestionError(f"Failed CRS normalization to EPSG:4326: {exc}") from exc

    dataset_id = str(uuid.uuid4())
    mapping_cfg = provenance.attribute_mapping or {}
    attr_records = gdf.drop(columns=["geometry"], errors="ignore").to_dict(orient="records")
    geometries = list(gdf.geometry)

    dataset_record = SpatialDatasetRegistryModel(
        id=dataset_id,
        dataset_key=provenance.dataset_key,
        layer_type=provenance.layer_type,
        dataset_name=provenance.dataset_name,
        dataset_version=provenance.dataset_version,
        source_organization=provenance.source_organization,
        source_url=provenance.source_url,
        source_format=source_format,
        source_crs=source_crs,
        normalized_crs=WGS84_CRS,
        publication_date=provenance.publication_date,
        effective_date=provenance.effective_date,
        licence_name=provenance.licence_name,
        licence_url=provenance.licence_url,
        attribution_text=provenance.attribution_text,
        is_authoritative=True,
        feature_count=len(geometries),
        content_sha256=content_sha256,
        ingested_by=provenance.ingested_by,
        ingested_at=datetime.utcnow(),
        metadata_json={"filename": os.path.basename(filename)},
    )
    db.add(dataset_record)

    seen_keys = set()
    for idx, (geom_obj, attrs) in enumerate(zip(geometries, attr_records)):
        if geom_obj is None or geom_obj.is_empty:
            raise SpatialIngestionError(f"Feature #{idx} has empty or null geometry.")
        try:
            norm = _ensure_multipolygon_or_polygon_geojson(geom_obj)
        except GeometryValidationError as exc:
            raise SpatialIngestionError(f"Feature #{idx} failed WGS84 geometry validation: {exc.message}") from exc

        src_feature_id = str(
            _pick_attr(attrs, mapping_cfg, "source_feature_id", ("feature_id", "id", "fid", "objectid", "lgd_code"))
            or f"{provenance.dataset_key}:{idx}"
        )

        if provenance.layer_type == "admin_boundary":
            level = str(
                _pick_attr(attrs, mapping_cfg, "admin_level", ("level",)) or provenance.admin_level or ""
            ).strip().lower()
            if level not in SUPPORTED_ADMIN_LEVELS:
                raise SpatialIngestionError(
                    f"Feature #{idx} missing valid admin_level ({SUPPORTED_ADMIN_LEVELS}); got '{level}'."
                )
            state_name = str(_pick_attr(attrs, mapping_cfg, "state_name", ("state", "stname")) or "Maharashtra")
            district_name = _pick_attr(attrs, mapping_cfg, "district_name", ("district", "dtname", "dist_name"))
            taluka_name = _pick_attr(attrs, mapping_cfg, "taluka_name", ("taluka", "subdist", "tehsil", "taluka_nam"))
            village_name = _pick_attr(attrs, mapping_cfg, "village_name", ("village", "vilname", "vill_name"))
            if level == "district" and not district_name:
                raise SpatialIngestionError(f"District boundary feature #{idx} is missing district_name.")
            if level == "taluka" and (not district_name or not taluka_name):
                raise SpatialIngestionError(f"Taluka boundary feature #{idx} requires district_name and taluka_name.")
            if level == "village" and (not district_name or not taluka_name or not village_name):
                raise SpatialIngestionError(
                    f"Village boundary feature #{idx} requires district_name, taluka_name, and village_name."
                )
            dedup_key = (level, src_feature_id)
            if dedup_key in seen_keys:
                src_feature_id = f"{src_feature_id}:{idx}"
            seen_keys.add((level, src_feature_id))
            db.add(
                AdministrativeBoundaryModel(
                    dataset_id=dataset_id,
                    admin_level=level,
                    state_name=state_name,
                    state_code=_pick_attr(attrs, mapping_cfg, "state_code", ("stcode",)),
                    district_name=str(district_name) if district_name else None,
                    district_code=_pick_attr(attrs, mapping_cfg, "district_code", ("dtcode",)),
                    taluka_name=str(taluka_name) if taluka_name else None,
                    taluka_code=_pick_attr(attrs, mapping_cfg, "taluka_code", ("sdtcode", "subdtcode")),
                    village_name=str(village_name) if village_name else None,
                    village_code=_pick_attr(attrs, mapping_cfg, "village_code", ("vilcode",)),
                    lgd_code=_pick_attr(attrs, mapping_cfg, "lgd_code", ("lgd", "lgd_id")),
                    source_feature_id=src_feature_id,
                    source_provenance=provenance.source_organization,
                    dataset_version=provenance.dataset_version,
                    publication_date=provenance.publication_date,
                    effective_date=provenance.effective_date,
                    licence=provenance.licence_name,
                    geometry_geojson=norm["geojson"],
                    geom=norm["wkt"],
                    is_verified=True,
                )
            )
        elif provenance.layer_type == "agro_climatic_zone":
            zone_code = str(
                _pick_attr(attrs, mapping_cfg, "zone_code", ("acz_code", "code")) or ""
            ).strip().upper()
            if zone_code not in AGRO_CLIMATIC_ZONE_BY_CODE:
                raise SpatialIngestionError(
                    f"Feature #{idx} has unrecognized Maharashtra agro-climatic zone_code '{zone_code}'. "
                    f"Allowed codes: {sorted(AGRO_CLIMATIC_ZONE_BY_CODE.keys())}."
                )
            spec = AGRO_CLIMATIC_ZONE_BY_CODE[zone_code]
            dedup_key = (zone_code, src_feature_id)
            if dedup_key in seen_keys:
                src_feature_id = f"{src_feature_id}:{idx}"
            seen_keys.add((zone_code, src_feature_id))
            db.add(
                AgroClimaticZoneModel(
                    dataset_id=dataset_id,
                    zone_code=spec.code,
                    zone_name=str(_pick_attr(attrs, mapping_cfg, "zone_name", ("acz_name", "name")) or spec.name),
                    zone_label=spec.label,
                    source_feature_id=src_feature_id,
                    source_provenance=provenance.source_organization,
                    dataset_version=provenance.dataset_version,
                    publication_date=provenance.publication_date,
                    effective_date=provenance.effective_date,
                    licence=provenance.licence_name,
                    geometry_geojson=norm["geojson"],
                    geom=norm["wkt"],
                    is_verified=True,
                )
            )
        else:
            unit_code = str(_pick_attr(attrs, mapping_cfg, "unit_code", ("smu_code", "code", "map_unit")) or "")
            unit_name = str(_pick_attr(attrs, mapping_cfg, "unit_name", ("smu_name", "name", "unit_desc")) or "")
            if not unit_code or not unit_name:
                raise SpatialIngestionError(
                    f"Soil mapping unit feature #{idx} requires both unit_code and unit_name."
                )
            dedup_key = (unit_code, src_feature_id)
            if dedup_key in seen_keys:
                src_feature_id = f"{src_feature_id}:{idx}"
            seen_keys.add((unit_code, src_feature_id))
            db.add(
                SoilMappingUnitModel(
                    dataset_id=dataset_id,
                    unit_code=unit_code,
                    unit_name=unit_name,
                    soil_series=_pick_attr(attrs, mapping_cfg, "soil_series", ("series",)),
                    texture_class=_pick_attr(attrs, mapping_cfg, "texture_class", ("texture",)),
                    depth_class=_pick_attr(attrs, mapping_cfg, "depth_class", ("depth",)),
                    drainage_class=_pick_attr(attrs, mapping_cfg, "drainage_class", ("drainage",)),
                    parent_material=_pick_attr(attrs, mapping_cfg, "parent_material", ("geology",)),
                    spatial_scale=_pick_attr(attrs, mapping_cfg, "spatial_scale", ("scale",)),
                    properties_json={k: v for k, v in attrs.items() if isinstance(v, (str, int, float, bool))},
                    source_feature_id=src_feature_id,
                    source_provenance=provenance.source_organization,
                    dataset_version=provenance.dataset_version,
                    publication_date=provenance.publication_date,
                    effective_date=provenance.effective_date,
                    licence=provenance.licence_name,
                    geometry_geojson=norm["geojson"],
                    geom=norm["wkt"],
                    is_verified=True,
                )
            )

    db.commit()
    return IngestionResult(
        dataset_id=dataset_id,
        dataset_key=provenance.dataset_key,
        layer_type=provenance.layer_type,
        dataset_version=provenance.dataset_version,
        source_format=source_format,
        source_crs=source_crs,
        normalized_crs=WGS84_CRS,
        feature_count=len(geometries),
        content_sha256=content_sha256,
        status="ingested",
    )
