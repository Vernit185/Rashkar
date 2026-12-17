"""SQLAlchemy spatial models for Maharashtra administrative boundaries, agro-climatic zones, soil mapping units, and dataset provenance."""

from __future__ import annotations

import uuid
from datetime import datetime
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from cropnet.services.api.app.models.soil_and_farm import Base
from cropnet.services.api.app.services.geospatial.postgis_types import GeometryColumn


class SpatialDatasetRegistryModel(Base):
    __tablename__ = "spatial_datasets"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_key = Column(String(150), nullable=False, unique=True, index=True)
    layer_type = Column(String(64), nullable=False, index=True)  # admin_boundary, agro_climatic_zone, soil_mapping_unit
    dataset_name = Column(String(200), nullable=False)
    dataset_version = Column(String(64), nullable=False)
    source_organization = Column(String(200), nullable=False)
    source_url = Column(String(500), nullable=True)
    source_format = Column(String(32), nullable=False)
    source_crs = Column(String(64), nullable=False)
    normalized_crs = Column(String(32), nullable=False, default="EPSG:4326")
    publication_date = Column(Date, nullable=True)
    effective_date = Column(Date, nullable=True)
    licence_name = Column(String(200), nullable=False)
    licence_url = Column(String(500), nullable=True)
    attribution_text = Column(Text, nullable=True)
    is_authoritative = Column(Boolean, nullable=False, default=True)
    feature_count = Column(Integer, nullable=False, default=0)
    content_sha256 = Column(String(64), nullable=False)
    ingested_by = Column(String(120), nullable=True)
    ingested_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    metadata_json = Column(JSON, nullable=True)

    admin_boundaries = relationship("AdministrativeBoundaryModel", back_populates="dataset", cascade="all, delete-orphan")
    agro_climatic_zones = relationship("AgroClimaticZoneModel", back_populates="dataset", cascade="all, delete-orphan")
    soil_mapping_units = relationship("SoilMappingUnitModel", back_populates="dataset", cascade="all, delete-orphan")


class AdministrativeBoundaryModel(Base):
    __tablename__ = "maharashtra_admin_boundaries"
    __table_args__ = (
        UniqueConstraint("dataset_id", "admin_level", "source_feature_id", name="uq_admin_boundary_dataset_feature"),
        Index("ix_admin_boundary_hierarchy", "admin_level", "district_name", "taluka_name", "village_name"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_id = Column(String(36), ForeignKey("spatial_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    admin_level = Column(String(32), nullable=False, index=True)  # state, district, taluka, village
    state_name = Column(String(100), nullable=False, default="Maharashtra")
    state_code = Column(String(32), nullable=True)
    district_name = Column(String(120), nullable=True, index=True)
    district_code = Column(String(32), nullable=True)
    taluka_name = Column(String(120), nullable=True, index=True)
    taluka_code = Column(String(32), nullable=True)
    village_name = Column(String(150), nullable=True, index=True)
    village_code = Column(String(64), nullable=True)
    lgd_code = Column(String(64), nullable=True, index=True)
    source_feature_id = Column(String(128), nullable=False)
    source_provenance = Column(String(255), nullable=False)
    dataset_version = Column(String(64), nullable=False)
    publication_date = Column(Date, nullable=True)
    effective_date = Column(Date, nullable=True)
    licence = Column(String(200), nullable=False)
    geometry_geojson = Column(JSON, nullable=False)
    geom = Column(GeometryColumn("GEOMETRY", 4326), nullable=True)
    is_verified = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    dataset = relationship("SpatialDatasetRegistryModel", back_populates="admin_boundaries")


class AgroClimaticZoneModel(Base):
    __tablename__ = "maharashtra_agro_climatic_zones"
    __table_args__ = (
        UniqueConstraint("dataset_id", "zone_code", "source_feature_id", name="uq_acz_dataset_zone_feature"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_id = Column(String(36), ForeignKey("spatial_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    zone_code = Column(String(16), nullable=False, index=True)  # VRL, VRN, GH, TR1, TR2, SC, AR, MR, HRM
    zone_name = Column(String(160), nullable=False)
    zone_label = Column(String(200), nullable=False)
    source_feature_id = Column(String(128), nullable=False)
    source_provenance = Column(String(255), nullable=False)
    dataset_version = Column(String(64), nullable=False)
    publication_date = Column(Date, nullable=True)
    effective_date = Column(Date, nullable=True)
    licence = Column(String(200), nullable=False)
    geometry_geojson = Column(JSON, nullable=False)
    geom = Column(GeometryColumn("GEOMETRY", 4326), nullable=True)
    is_verified = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    dataset = relationship("SpatialDatasetRegistryModel", back_populates="agro_climatic_zones")


class SoilMappingUnitModel(Base):
    __tablename__ = "maharashtra_soil_mapping_units"
    __table_args__ = (
        UniqueConstraint("dataset_id", "unit_code", "source_feature_id", name="uq_smu_dataset_unit_feature"),
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_id = Column(String(36), ForeignKey("spatial_datasets.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_code = Column(String(64), nullable=False, index=True)
    unit_name = Column(String(200), nullable=False)
    soil_series = Column(String(150), nullable=True)
    texture_class = Column(String(100), nullable=True)
    depth_class = Column(String(100), nullable=True)
    drainage_class = Column(String(100), nullable=True)
    parent_material = Column(String(150), nullable=True)
    spatial_scale = Column(String(64), nullable=True)
    properties_json = Column(JSON, nullable=True)
    source_feature_id = Column(String(128), nullable=False)
    source_provenance = Column(String(255), nullable=False)
    dataset_version = Column(String(64), nullable=False)
    publication_date = Column(Date, nullable=True)
    effective_date = Column(Date, nullable=True)
    licence = Column(String(200), nullable=False)
    geometry_geojson = Column(JSON, nullable=False)
    geom = Column(GeometryColumn("GEOMETRY", 4326), nullable=True)
    is_verified = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    dataset = relationship("SpatialDatasetRegistryModel", back_populates="soil_mapping_units")
