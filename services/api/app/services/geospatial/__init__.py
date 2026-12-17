"""Geospatial constants, PostGIS column types, and WGS84 geometry validation helpers."""

from cropnet.services.api.app.services.geospatial.constants import (
    ACRES_PER_HECTARE,
    AGRO_CLIMATIC_ZONE_BY_CODE,
    BOUNDARY_AMBIGUITY_BUFFER_DEGREES,
    MAHARASHTRA_AGRO_CLIMATIC_ZONES,
    MAHARASHTRA_BOUNDS,
    SUPPORTED_GEOMETRY_TYPES,
    WGS84_CRS,
    WGS84_SRID,
)
from cropnet.services.api.app.services.geospatial.geometry import (
    AREA_PROVENANCE_FARMER_DECLARED_POINT,
    AREA_PROVENANCE_POINT_UNSPECIFIED,
    AREA_PROVENANCE_POLYGON_CALCULATED,
    AREA_PROVENANCE_POLYGON_WITH_DECLARED_NOTE,
    AreaProvenanceResult,
    GeometryValidationError,
    ValidatedGeometry,
    calculate_geodesic_area_hectares,
    geojson_to_sampling_polygon,
    resolve_area_provenance,
    validate_geojson_geometry,
)

__all__ = [
    "ACRES_PER_HECTARE",
    "AGRO_CLIMATIC_ZONE_BY_CODE",
    "AREA_PROVENANCE_FARMER_DECLARED_POINT",
    "AREA_PROVENANCE_POINT_UNSPECIFIED",
    "AREA_PROVENANCE_POLYGON_CALCULATED",
    "AREA_PROVENANCE_POLYGON_WITH_DECLARED_NOTE",
    "AreaProvenanceResult",
    "BOUNDARY_AMBIGUITY_BUFFER_DEGREES",
    "GeometryValidationError",
    "MAHARASHTRA_AGRO_CLIMATIC_ZONES",
    "MAHARASHTRA_BOUNDS",
    "SUPPORTED_GEOMETRY_TYPES",
    "ValidatedGeometry",
    "WGS84_CRS",
    "WGS84_SRID",
    "calculate_geodesic_area_hectares",
    "geojson_to_sampling_polygon",
    "resolve_area_provenance",
    "validate_geojson_geometry",
]
