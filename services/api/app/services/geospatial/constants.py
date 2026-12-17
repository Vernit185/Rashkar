"""Canonical geospatial constants for CropNet Maharashtra Spatial Foundation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

WGS84_SRID: int = 4326
WGS84_CRS: str = "EPSG:4326"

SQ_METERS_PER_HECTARE: float = 10000.0
ACRES_PER_HECTARE: float = 2.471053814671653

# Explicit tolerance (~11 meters at equator) for detecting boundary-edge ambiguity
# on PostGIS ST_DWithin / Shapely distance checks.
BOUNDARY_AMBIGUITY_BUFFER_DEGREES: float = 0.0001

# Advisory geographic extent of Maharashtra state in WGS84 (lon, lat)
MAHARASHTRA_BOUNDS: Dict[str, float] = {
    "min_lon": 72.60,
    "max_lon": 80.95,
    "min_lat": 15.60,
    "max_lat": 22.10,
}

SUPPORTED_GEOMETRY_TYPES: Tuple[str, ...] = ("Point", "Polygon", "MultiPolygon")


@dataclass(frozen=True)
class AgroClimaticZoneSpec:
    code: str
    name: str
    label: str


# Official 9 Maharashtra Agro-Climatic Zones (MPKV / NARP / ICAR classification).
# Identifiers MUST stay synchronized across backend, web, and mobile.
MAHARASHTRA_AGRO_CLIMATIC_ZONES: Tuple[AgroClimaticZoneSpec, ...] = (
    AgroClimaticZoneSpec(
        code="VRL",
        name="Very High Rainfall with Lateritic Soils",
        label="VRL - Very High Rainfall with Lateritic Soils",
    ),
    AgroClimaticZoneSpec(
        code="VRN",
        name="Very High Rainfall with Non-Lateritic Soils",
        label="VRN - Very High Rainfall with Non-Lateritic Soils",
    ),
    AgroClimaticZoneSpec(
        code="GH",
        name="Ghat Zone",
        label="GH - Ghat Zone",
    ),
    AgroClimaticZoneSpec(
        code="TR1",
        name="Transition Zone I",
        label="TR1 - Transition Zone I",
    ),
    AgroClimaticZoneSpec(
        code="TR2",
        name="Transition Zone II",
        label="TR2 - Transition Zone II",
    ),
    AgroClimaticZoneSpec(
        code="SC",
        name="Scarcity Zone",
        label="SC - Scarcity Zone",
    ),
    AgroClimaticZoneSpec(
        code="AR",
        name="Assured Rainfall Zone",
        label="AR - Assured Rainfall Zone",
    ),
    AgroClimaticZoneSpec(
        code="MR",
        name="Moderate Rainfall Zone",
        label="MR - Moderate Rainfall Zone",
    ),
    AgroClimaticZoneSpec(
        code="HRM",
        name="High Rainfall with Mixed-Parent-Material Soils",
        label="HRM - High Rainfall with Mixed-Parent-Material Soils",
    ),
)

AGRO_CLIMATIC_ZONE_BY_CODE: Dict[str, AgroClimaticZoneSpec] = {
    zone.code: zone for zone in MAHARASHTRA_AGRO_CLIMATIC_ZONES
}
