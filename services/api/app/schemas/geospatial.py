"""Pydantic schemas for Maharashtra spatial datasets, lookups, multi-zone intersections, and soil coverage."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from cropnet.services.api.app.schemas.farm import GeoJSONGeometry


class AgroClimaticZoneCatalogItem(BaseModel):
    code: str
    name: str
    label: str
    loaded_in_db: bool = False


class AgroClimaticZoneCatalogResponse(BaseModel):
    zones: List[AgroClimaticZoneCatalogItem]
    verified_polygon_coverage_loaded: bool
    note: Optional[str] = None


class DatasetSummarySchema(BaseModel):
    dataset_id: str
    dataset_key: str
    layer_type: str
    dataset_name: str
    dataset_version: str
    source_organization: str
    source_url: Optional[str] = None
    source_format: str
    source_crs: str
    normalized_crs: str
    publication_date: Optional[date] = None
    effective_date: Optional[date] = None
    licence_name: str
    licence_url: Optional[str] = None
    attribution_text: Optional[str] = None
    is_authoritative: bool
    feature_count: int
    content_sha256: str
    ingested_at: Optional[datetime] = None


class DatasetIngestResponse(BaseModel):
    dataset_id: str
    dataset_key: str
    layer_type: str
    dataset_version: str
    source_format: str
    source_crs: str
    normalized_crs: str
    feature_count: int
    content_sha256: str
    status: str


class AdminBoundaryCandidateSchema(BaseModel):
    admin_level: str
    state: Optional[str] = None
    district: Optional[str] = None
    taluka: Optional[str] = None
    village: Optional[str] = None
    lgd_code: Optional[str] = None
    source_provenance: str
    dataset_version: str
    licence: str


class AdminHierarchyLookupSchema(BaseModel):
    coverage_status: str
    is_authoritative_postgis: bool
    spatial_query_engine: str
    resolved_hierarchy: Dict[str, Optional[str]]
    level_statuses: Dict[str, str]
    boundary_ambiguous: bool = False
    candidates: List[AdminBoundaryCandidateSchema] = Field(default_factory=list)
    note: Optional[str] = None


class AgroClimaticZoneIntersectionSchema(BaseModel):
    zone_code: str
    zone_name: str
    zone_label: str
    area_hectares: float
    area_acres: float
    percentage_of_farm_mapped_area: Optional[float] = None
    containment_status: str
    source_provenance: str
    dataset_version: str
    licence: str


class AgroClimaticZoneAnalysisSchema(BaseModel):
    coverage_status: str
    is_authoritative_postgis: bool
    spatial_query_engine: str
    is_multi_zone: bool = False
    boundary_ambiguous: bool = False
    total_farm_area_hectares: float
    mapped_area_hectares: float
    unmapped_area_hectares: float
    mapped_coverage_percent: float
    intersections: List[AgroClimaticZoneIntersectionSchema] = Field(default_factory=list)
    overall_summary: str


class SpatialAnalyzeRequest(BaseModel):
    geometry: GeoJSONGeometry
    include_live_raster: bool = False


class FarmSpatialAnalysisResponse(BaseModel):
    farm_id: Optional[str] = None
    geometry_type: str
    srid: int = 4326
    calculated_area_hectares: float
    calculated_area_acres: float
    declared_area_hectares: Optional[float] = None
    declared_area_acres: Optional[float] = None
    area_provenance: str
    centroid: Dict[str, float]
    representative_point: Dict[str, float]
    within_maharashtra_bounds: bool
    administrative_lookup: AdminHierarchyLookupSchema
    agro_climatic_zones: AgroClimaticZoneAnalysisSchema
    soil_coverage: Dict[str, Any]
    provenance: Dict[str, Any]


class AdminBoundarySearchItem(BaseModel):
    id: str
    admin_level: str
    state: Optional[str] = None
    district: Optional[str] = None
    taluka: Optional[str] = None
    village: Optional[str] = None
    lgd_code: Optional[str] = None
    centroid: Dict[str, float]
    source_provenance: str
    dataset_version: str
    licence: str


class AdminBoundarySearchResponse(BaseModel):
    has_verified_coverage: bool
    results: List[AdminBoundarySearchItem] = Field(default_factory=list)
    message: Optional[str] = None
