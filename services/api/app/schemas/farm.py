"""Pydantic request and response schemas for farms with Point, Polygon, and MultiPolygon support."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, model_validator

from cropnet.services.api.app.services.geospatial.geometry import (
    GeometryValidationError,
    validate_geojson_geometry,
)


class GeoJSONPointGeometry(BaseModel):
    type: Literal["Point"] = "Point"
    coordinates: List[float] = Field(..., description="[longitude, latitude] in WGS84 / EPSG:4326")

    @model_validator(mode="after")
    def validate_wgs84(self) -> "GeoJSONPointGeometry":
        try:
            validated = validate_geojson_geometry({"type": self.type, "coordinates": self.coordinates})
        except GeometryValidationError as exc:
            raise ValueError(exc.message) from exc
        self.coordinates = validated.geojson["coordinates"]
        return self


class GeoJSONPolygonGeometry(BaseModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: List[List[List[float]]] = Field(
        ...,
        description="Array of closed LinearRings in [longitude, latitude] (exterior ring + optional holes).",
    )

    @model_validator(mode="after")
    def validate_wgs84(self) -> "GeoJSONPolygonGeometry":
        try:
            validated = validate_geojson_geometry({"type": self.type, "coordinates": self.coordinates})
        except GeometryValidationError as exc:
            raise ValueError(exc.message) from exc
        self.coordinates = validated.geojson["coordinates"]
        return self


class GeoJSONMultiPolygonGeometry(BaseModel):
    type: Literal["MultiPolygon"] = "MultiPolygon"
    coordinates: List[List[List[List[float]]]] = Field(
        ...,
        description="Array of Polygon coordinate arrays in [longitude, latitude].",
    )

    @model_validator(mode="after")
    def validate_wgs84(self) -> "GeoJSONMultiPolygonGeometry":
        try:
            validated = validate_geojson_geometry({"type": self.type, "coordinates": self.coordinates})
        except GeometryValidationError as exc:
            raise ValueError(exc.message) from exc
        self.coordinates = validated.geojson["coordinates"]
        return self


GeoJSONGeometry = Annotated[
    Union[GeoJSONPointGeometry, GeoJSONPolygonGeometry, GeoJSONMultiPolygonGeometry],
    Field(discriminator="type"),
]


class FarmBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    village: Optional[str] = None
    taluka: Optional[str] = Field(
        None,
        description="Taluka name (resolved automatically if verified boundaries are loaded, or entered by farmer).",
    )
    district: Optional[str] = None
    state: str = "Maharashtra"
    irrigation_type: Optional[str] = Field("unknown", description="rainfed, irrigated, mixed, unknown")
    water_source: Optional[str] = Field("unknown", description="rainfall, canal, borewell, well, other, unknown")


class FarmCreate(FarmBase):
    geometry: GeoJSONGeometry
    declared_area_hectares: Optional[float] = Field(
        None, gt=0, description="Farmer-declared farm area in hectares (preserved separately from polygon area)."
    )
    declared_area_acres: Optional[float] = Field(
        None, gt=0, description="Farmer-declared farm area in acres (preserved separately from polygon area)."
    )


class FarmUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    village: Optional[str] = None
    taluka: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    irrigation_type: Optional[str] = None
    water_source: Optional[str] = None
    geometry: Optional[GeoJSONGeometry] = None
    declared_area_hectares: Optional[float] = Field(None, gt=0)
    declared_area_acres: Optional[float] = Field(None, gt=0)


class FarmResponse(FarmBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    geometry_type: str = "Polygon"
    geometry: GeoJSONGeometry
    calculated_area_hectares: float
    calculated_area_acres: float
    declared_area_hectares: Optional[float] = None
    declared_area_acres: Optional[float] = None
    effective_area_hectares: Optional[float] = None
    effective_area_acres: Optional[float] = None
    area_provenance: str = "polygon_calculated"
    centroid_latitude: float
    centroid_longitude: float
    latitude: float
    longitude: float
    spatial_context: Optional[Dict[str, Any]] = None
    created_at: datetime
    updated_at: datetime
