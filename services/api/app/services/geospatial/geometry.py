"""Shared WGS84 / EPSG:4326 GeoJSON geometry validation and geodesic computation service."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from pyproj import Geod
from shapely.geometry import MultiPolygon, Point, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

from cropnet.services.api.app.services.geospatial.constants import (
    ACRES_PER_HECTARE,
    MAHARASHTRA_BOUNDS,
    SQ_METERS_PER_HECTARE,
    SUPPORTED_GEOMETRY_TYPES,
    WGS84_SRID,
)

WGS84_GEOD = Geod(ellps="WGS84")

AREA_PROVENANCE_POLYGON_CALCULATED = "polygon_calculated"
AREA_PROVENANCE_FARMER_DECLARED_POINT = "farmer_declared_point_farm"
AREA_PROVENANCE_POLYGON_WITH_DECLARED_NOTE = "polygon_with_farmer_declared_override"
AREA_PROVENANCE_POINT_UNSPECIFIED = "point_only_area_unspecified"


class GeometryValidationError(ValueError):
    """Raised when GeoJSON geometry fails strict WGS84 or topological validation."""

    def __init__(self, message: str, code: str = "invalid_geometry") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class ValidatedGeometry:
    geojson: Dict[str, Any]
    geometry_type: str
    shapely_geom: BaseGeometry
    wkt: str
    ewkt: str
    srid: int
    calculated_area_hectares: float
    calculated_area_acres: float
    centroid_latitude: float
    centroid_longitude: float
    representative_latitude: float
    representative_longitude: float
    has_holes: bool
    part_count: int
    vertex_count: int
    within_maharashtra_bounds: bool


@dataclass(frozen=True)
class AreaProvenanceResult:
    calculated_area_hectares: float
    calculated_area_acres: float
    declared_area_hectares: Optional[float]
    declared_area_acres: Optional[float]
    effective_area_hectares: Optional[float]
    effective_area_acres: Optional[float]
    area_provenance: str


def _validate_position(pos: Any, path: str) -> List[float]:
    if not isinstance(pos, (list, tuple)) or len(pos) < 2:
        raise GeometryValidationError(
            f"{path} must be a GeoJSON [longitude, latitude] coordinate pair.",
            code="invalid_coordinate_pair",
        )
    raw_lon, raw_lat = pos[0], pos[1]
    if isinstance(raw_lon, bool) or isinstance(raw_lat, bool):
        raise GeometryValidationError(
            f"{path} contains boolean values instead of numeric [longitude, latitude].",
            code="non_numeric_coordinate",
        )
    try:
        lon = float(raw_lon)
        lat = float(raw_lat)
    except (TypeError, ValueError) as exc:
        raise GeometryValidationError(
            f"{path} contains non-numeric coordinates: {pos!r}.",
            code="non_numeric_coordinate",
        ) from exc

    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise GeometryValidationError(
            f"{path} contains non-finite coordinates (NaN or Infinity).",
            code="non_finite_coordinate",
        )

    if len(pos) > 2:
        try:
            elev = float(pos[2])
        except (TypeError, ValueError) as exc:
            raise GeometryValidationError(
                f"{path} elevation value is not numeric.",
                code="non_numeric_coordinate",
            ) from exc
        if not math.isfinite(elev):
            raise GeometryValidationError(
                f"{path} elevation must be finite.",
                code="non_finite_coordinate",
            )

    if not (-180.0 <= lon <= 180.0):
        raise GeometryValidationError(
            f"{path} longitude {lon} is outside valid WGS84 range [-180, 180]. "
            "Projected coordinates (e.g. UTM meters) are not accepted; supply EPSG:4326 [longitude, latitude].",
            code="projected_or_out_of_range_longitude",
        )

    if not (-90.0 <= lat <= 90.0):
        hint = (
            " Coordinates look like swapped [latitude, longitude] or projected CRS values."
            if -180.0 <= lat <= 180.0
            else " Projected coordinates are not accepted; supply EPSG:4326 [longitude, latitude]."
        )
        raise GeometryValidationError(
            f"{path} latitude {lat} is outside valid WGS84 range [-90, 90].{hint}",
            code="projected_or_out_of_range_latitude",
        )

    return [lon, lat]


def _validate_linear_ring(ring: Any, path: str) -> List[List[float]]:
    if not isinstance(ring, (list, tuple)):
        raise GeometryValidationError(
            f"{path} must be an array of [longitude, latitude] positions.",
            code="invalid_ring_structure",
        )
    if len(ring) < 4:
        raise GeometryValidationError(
            f"{path} must contain at least 4 positions to form a closed GeoJSON LinearRing.",
            code="ring_too_short",
        )
    normalized = [_validate_position(pt, f"{path}[{idx}]") for idx, pt in enumerate(ring)]
    if normalized[0] != normalized[-1]:
        raise GeometryValidationError(
            f"{path} is not closed: first coordinate {normalized[0]} must equal last coordinate {normalized[-1]}.",
            code="unclosed_ring",
        )
    return normalized


def _validate_polygon_rings(rings: Any, path: str) -> Tuple[List[List[List[float]]], int]:
    if not isinstance(rings, (list, tuple)) or len(rings) < 1:
        raise GeometryValidationError(
            f"{path} must have at least one exterior linear ring.",
            code="missing_exterior_ring",
        )
    normalized_rings: List[List[List[float]]] = []
    vertices = 0
    for idx, ring in enumerate(rings):
        ring_label = "exterior ring" if idx == 0 else f"hole ring {idx}"
        norm = _validate_linear_ring(ring, f"{path} ({ring_label})")
        normalized_rings.append(norm)
        vertices += len(norm)
    return normalized_rings, vertices


def _polygon_geodesic_sqm(poly: Polygon) -> float:
    """Compute geodesic area in m^2, subtracting interior holes regardless of ring winding order."""
    ext_sqm, _ = WGS84_GEOD.geometry_area_perimeter(Polygon(poly.exterior))
    hole_sqm = sum(
        abs(WGS84_GEOD.geometry_area_perimeter(Polygon(interior))[0])
        for interior in poly.interiors
    )
    return max(abs(ext_sqm) - hole_sqm, 0.0)


def calculate_geodesic_area_hectares(geom: BaseGeometry) -> float:
    """Calculate exact WGS84 geodesic area in hectares (returns 0.0 for Points)."""
    if geom.is_empty:
        return 0.0
    if isinstance(geom, Point):
        return 0.0
    if isinstance(geom, Polygon):
        return _polygon_geodesic_sqm(geom) / SQ_METERS_PER_HECTARE
    if isinstance(geom, MultiPolygon):
        total_sqm = sum(_polygon_geodesic_sqm(part) for part in geom.geoms)
        return total_sqm / SQ_METERS_PER_HECTARE
    raise GeometryValidationError(
        f"Geodesic area calculation does not support geometry type '{geom.geom_type}'.",
        code="unsupported_geometry_type",
    )


def _is_within_maharashtra_bounds(geom: BaseGeometry) -> bool:
    min_lon, min_lat, max_lon, max_lat = geom.bounds
    return (
        min_lon >= MAHARASHTRA_BOUNDS["min_lon"]
        and max_lon <= MAHARASHTRA_BOUNDS["max_lon"]
        and min_lat >= MAHARASHTRA_BOUNDS["min_lat"]
        and max_lat <= MAHARASHTRA_BOUNDS["max_lat"]
    )


def validate_geojson_geometry(raw_geojson: Any) -> ValidatedGeometry:
    """Validate GeoJSON Point, Polygon, or MultiPolygon in WGS84 / EPSG:4326 [lon, lat]."""
    if not isinstance(raw_geojson, dict):
        raise GeometryValidationError(
            "Geometry must be a GeoJSON object with 'type' and 'coordinates'.",
            code="invalid_geojson_object",
        )

    geom_type = raw_geojson.get("type")
    if geom_type not in SUPPORTED_GEOMETRY_TYPES:
        raise GeometryValidationError(
            f"Unsupported GeoJSON geometry type '{geom_type}'. Allowed types: {', '.join(SUPPORTED_GEOMETRY_TYPES)}.",
            code="unsupported_geometry_type",
        )

    coords = raw_geojson.get("coordinates")
    if coords is None:
        raise GeometryValidationError(
            f"GeoJSON {geom_type} is missing 'coordinates'.",
            code="missing_coordinates",
        )

    has_holes = False
    part_count = 1
    vertex_count = 1
    normalized_geojson: Dict[str, Any]

    if geom_type == "Point":
        pt = _validate_position(coords, "Point.coordinates")
        normalized_geojson = {"type": "Point", "coordinates": pt}
        has_holes = False
        part_count = 1
        vertex_count = 1
    elif geom_type == "Polygon":
        rings, vertex_count = _validate_polygon_rings(coords, "Polygon.coordinates")
        normalized_geojson = {"type": "Polygon", "coordinates": rings}
        has_holes = len(rings) > 1
        part_count = 1
    else:
        # MultiPolygon
        if not isinstance(coords, (list, tuple)) or len(coords) < 1:
            raise GeometryValidationError(
                "MultiPolygon.coordinates must contain at least one polygon.",
                code="empty_multipolygon",
            )
        norm_polys: List[List[List[List[float]]]] = []
        vertex_count = 0
        for p_idx, poly_rings in enumerate(coords):
            norm_rings, v_count = _validate_polygon_rings(
                poly_rings, f"MultiPolygon.coordinates[{p_idx}]"
            )
            norm_polys.append(norm_rings)
            vertex_count += v_count
            if len(norm_rings) > 1:
                has_holes = True
        normalized_geojson = {"type": "MultiPolygon", "coordinates": norm_polys}
        part_count = len(norm_polys)

    try:
        geom = shape(normalized_geojson)
    except Exception as exc:
        raise GeometryValidationError(
            f"Could not construct valid {geom_type} geometry: {exc}",
            code="shapely_construction_error",
        ) from exc

    if geom.is_empty:
        raise GeometryValidationError(
            f"GeoJSON {geom_type} must not be empty.",
            code="empty_geometry",
        )

    if not geom.is_valid:
        reason = explain_validity(geom)
        raise GeometryValidationError(
            f"Invalid {geom_type} topology ({reason}). Please fix self-intersections or invalid rings.",
            code="invalid_topology",
        )

    if geom_type in ("Polygon", "MultiPolygon"):
        area_hectares = calculate_geodesic_area_hectares(geom)
        if area_hectares <= 0.0:
            raise GeometryValidationError(
                f"GeoJSON {geom_type} has zero area. Supply distinct non-collinear boundary vertices.",
                code="zero_area_polygon",
            )
        if isinstance(geom, MultiPolygon):
            for p_idx, part in enumerate(geom.geoms):
                if calculate_geodesic_area_hectares(part) <= 0.0:
                    raise GeometryValidationError(
                        f"MultiPolygon part {p_idx} has zero area.",
                        code="zero_area_polygon",
                    )
    else:
        area_hectares = 0.0

    area_acres = area_hectares * ACRES_PER_HECTARE
    centroid = geom.centroid
    rep_point = geom.representative_point()

    return ValidatedGeometry(
        geojson=normalized_geojson,
        geometry_type=geom_type,
        shapely_geom=geom,
        wkt=geom.wkt,
        ewkt=f"SRID={WGS84_SRID};{geom.wkt}",
        srid=WGS84_SRID,
        calculated_area_hectares=round(area_hectares, 4),
        calculated_area_acres=round(area_acres, 4),
        centroid_latitude=float(centroid.y),
        centroid_longitude=float(centroid.x),
        representative_latitude=float(rep_point.y),
        representative_longitude=float(rep_point.x),
        has_holes=has_holes,
        part_count=part_count,
        vertex_count=vertex_count,
        within_maharashtra_bounds=_is_within_maharashtra_bounds(geom),
    )


def geojson_to_sampling_polygon(raw_geojson: Dict[str, Any]) -> Polygon:
    """Return a Shapely Polygon suitable for raster window extraction from Point/Polygon/MultiPolygon."""
    validated = validate_geojson_geometry(raw_geojson)
    geom = validated.shapely_geom
    if isinstance(geom, Point):
        lon, lat = float(geom.x), float(geom.y)
        eps = 0.0001
        return Polygon(
            [
                (lon - eps, lat - eps),
                (lon + eps, lat - eps),
                (lon + eps, lat + eps),
                (lon - eps, lat + eps),
                (lon - eps, lat - eps),
            ]
        )
    if isinstance(geom, MultiPolygon):
        return max(geom.geoms, key=lambda part: part.area)
    assert isinstance(geom, Polygon)
    return geom


def resolve_area_provenance(
    *,
    geometry_type: str,
    calculated_area_hectares: float,
    calculated_area_acres: float,
    declared_area_hectares: Optional[float] = None,
    declared_area_acres: Optional[float] = None,
) -> AreaProvenanceResult:
    """Resolve polygon vs farmer-declared area without ever overwriting or mutating geometry."""
    decl_ha: Optional[float] = None
    decl_ac: Optional[float] = None

    if declared_area_hectares is not None:
        if declared_area_hectares <= 0:
            raise GeometryValidationError(
                "declared_area_hectares must be positive when provided.",
                code="invalid_declared_area",
            )
        decl_ha = round(float(declared_area_hectares), 4)
        decl_ac = (
            round(float(declared_area_acres), 4)
            if declared_area_acres is not None
            else round(decl_ha * ACRES_PER_HECTARE, 4)
        )
    elif declared_area_acres is not None:
        if declared_area_acres <= 0:
            raise GeometryValidationError(
                "declared_area_acres must be positive when provided.",
                code="invalid_declared_area",
            )
        decl_ac = round(float(declared_area_acres), 4)
        decl_ha = round(decl_ac / ACRES_PER_HECTARE, 4)

    if geometry_type == "Point":
        if decl_ha is not None:
            return AreaProvenanceResult(
                calculated_area_hectares=0.0,
                calculated_area_acres=0.0,
                declared_area_hectares=decl_ha,
                declared_area_acres=decl_ac,
                effective_area_hectares=decl_ha,
                effective_area_acres=decl_ac,
                area_provenance=AREA_PROVENANCE_FARMER_DECLARED_POINT,
            )
        return AreaProvenanceResult(
            calculated_area_hectares=0.0,
            calculated_area_acres=0.0,
            declared_area_hectares=None,
            declared_area_acres=None,
            effective_area_hectares=None,
            effective_area_acres=None,
            area_provenance=AREA_PROVENANCE_POINT_UNSPECIFIED,
        )

    provenance = (
        AREA_PROVENANCE_POLYGON_WITH_DECLARED_NOTE
        if decl_ha is not None
        else AREA_PROVENANCE_POLYGON_CALCULATED
    )
    return AreaProvenanceResult(
        calculated_area_hectares=round(calculated_area_hectares, 4),
        calculated_area_acres=round(calculated_area_acres, 4),
        declared_area_hectares=decl_ha,
        declared_area_acres=decl_ac,
        effective_area_hectares=round(calculated_area_hectares, 4),
        effective_area_acres=round(calculated_area_acres, 4),
        area_provenance=provenance,
    )
