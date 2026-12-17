"""Phase 1 Maharashtra geospatial foundation: PostGIS, farm geometry & spatial reference tables

Revision ID: 012_phase1_geospatial_foundation
Revises: 011_stabilization_schema_fixes
Create Date: 2026-12-17 18:10:00.000000
"""

from __future__ import annotations

import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from cropnet.services.api.app.services.geospatial.geometry import (
    AREA_PROVENANCE_POINT_UNSPECIFIED,
    AREA_PROVENANCE_POLYGON_CALCULATED,
    GeometryValidationError,
    validate_geojson_geometry,
)
from cropnet.services.api.app.services.geospatial.postgis_types import GeometryColumn

revision: str = "012_phase1_geospatial_foundation"
down_revision: Union[str, None] = "011_stabilization_schema_fixes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(inspector: sa.Inspector, table_name: str) -> bool:
    return table_name in inspector.get_table_names()


def _existing_cols(inspector: sa.Inspector, table_name: str) -> set[str]:
    if not _has_table(inspector, table_name):
        return set()
    return {c["name"] for c in inspector.get_columns(table_name)}


def _existing_indexes(inspector: sa.Inspector, table_name: str) -> set[str]:
    if not _has_table(inspector, table_name):
        return set()
    return {idx["name"] for idx in inspector.get_indexes(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    dialect_name = bind.dialect.name
    is_postgres = dialect_name == "postgresql"
    inspector = sa.inspect(bind)

    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    # 1. Extend farms table with authoritative PostGIS geometry & area provenance
    if _has_table(inspector, "farms"):
        farm_cols = _existing_cols(inspector, "farms")
        with op.batch_alter_table("farms") as batch_op:
            batch_op.alter_column("taluka", existing_type=sa.String(length=100), nullable=True)
            batch_op.alter_column("district", existing_type=sa.String(length=100), nullable=True)
            if "geometry_type" not in farm_cols:
                batch_op.add_column(
                    sa.Column("geometry_type", sa.String(length=32), nullable=False, server_default="Polygon")
                )
            if "declared_area_hectares" not in farm_cols:
                batch_op.add_column(sa.Column("declared_area_hectares", sa.Float(), nullable=True))
            if "declared_area_acres" not in farm_cols:
                batch_op.add_column(sa.Column("declared_area_acres", sa.Float(), nullable=True))
            if "area_provenance" not in farm_cols:
                batch_op.add_column(
                    sa.Column(
                        "area_provenance",
                        sa.String(length=64),
                        nullable=False,
                        server_default=AREA_PROVENANCE_POLYGON_CALCULATED,
                    )
                )
            if "geom" not in farm_cols and not is_postgres:
                batch_op.add_column(sa.Column("geom", sa.Text(), nullable=True))

        if is_postgres:
            if "geom" not in farm_cols:
                op.execute("ALTER TABLE farms ADD COLUMN geom geometry(GEOMETRY, 4326)")
            if "ix_farms_geom_gist" not in _existing_indexes(inspector, "farms"):
                op.execute("CREATE INDEX ix_farms_geom_gist ON farms USING GIST (geom)")

        # Non-destructive backfill from geometry_geojson without repairing or inventing invalid geometries
        rows = bind.execute(sa.text("SELECT id, geometry_geojson FROM farms")).fetchall()
        for row in rows:
            farm_id = row[0]
            raw_geojson = row[1]
            if isinstance(raw_geojson, str):
                try:
                    raw_geojson = json.loads(raw_geojson)
                except Exception:
                    raw_geojson = None
            try:
                validated = validate_geojson_geometry(raw_geojson)
            except GeometryValidationError:
                # Explicitly preserve invalid legacy rows without inventing or repairing geometry
                continue

            provenance = (
                AREA_PROVENANCE_POINT_UNSPECIFIED
                if validated.geometry_type == "Point"
                else AREA_PROVENANCE_POLYGON_CALCULATED
            )
            if is_postgres:
                bind.execute(
                    sa.text(
                        "UPDATE farms "
                        "SET geom = ST_GeomFromText(:wkt, 4326), "
                        "geometry_type = :gtype, "
                        "area_provenance = :prov "
                        "WHERE id = :fid"
                    ),
                    {
                        "wkt": validated.wkt,
                        "gtype": validated.geometry_type,
                        "prov": provenance,
                        "fid": farm_id,
                    },
                )
            else:
                bind.execute(
                    sa.text(
                        "UPDATE farms "
                        "SET geom = :wkt, "
                        "geometry_type = :gtype, "
                        "area_provenance = :prov "
                        "WHERE id = :fid"
                    ),
                    {
                        "wkt": validated.wkt,
                        "gtype": validated.geometry_type,
                        "prov": provenance,
                        "fid": farm_id,
                    },
                )

    # 2. Spatial dataset provenance & licence registry
    if not _has_table(inspector, "spatial_datasets"):
        op.create_table(
            "spatial_datasets",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("dataset_key", sa.String(length=150), nullable=False, unique=True),
            sa.Column("layer_type", sa.String(length=64), nullable=False),
            sa.Column("dataset_name", sa.String(length=200), nullable=False),
            sa.Column("dataset_version", sa.String(length=64), nullable=False),
            sa.Column("source_organization", sa.String(length=200), nullable=False),
            sa.Column("source_url", sa.String(length=500), nullable=True),
            sa.Column("source_format", sa.String(length=32), nullable=False),
            sa.Column("source_crs", sa.String(length=64), nullable=False),
            sa.Column("normalized_crs", sa.String(length=32), nullable=False, server_default="EPSG:4326"),
            sa.Column("publication_date", sa.Date(), nullable=True),
            sa.Column("effective_date", sa.Date(), nullable=True),
            sa.Column("licence_name", sa.String(length=200), nullable=False),
            sa.Column("licence_url", sa.String(length=500), nullable=True),
            sa.Column("attribution_text", sa.Text(), nullable=True),
            sa.Column("is_authoritative", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("feature_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("ingested_by", sa.String(length=120), nullable=True),
            sa.Column("ingested_at", sa.DateTime(), nullable=False),
            sa.Column("metadata_json", sa.JSON(), nullable=True),
        )
        op.create_index("ix_spatial_datasets_dataset_key", "spatial_datasets", ["dataset_key"])
        op.create_index("ix_spatial_datasets_layer_type", "spatial_datasets", ["layer_type"])

    # 3. Maharashtra administrative boundaries (state, district, taluka, village)
    if not _has_table(inspector, "maharashtra_admin_boundaries"):
        op.create_table(
            "maharashtra_admin_boundaries",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "dataset_id",
                sa.String(length=36),
                sa.ForeignKey("spatial_datasets.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("admin_level", sa.String(length=32), nullable=False),
            sa.Column("state_name", sa.String(length=100), nullable=False, server_default="Maharashtra"),
            sa.Column("state_code", sa.String(length=32), nullable=True),
            sa.Column("district_name", sa.String(length=120), nullable=True),
            sa.Column("district_code", sa.String(length=32), nullable=True),
            sa.Column("taluka_name", sa.String(length=120), nullable=True),
            sa.Column("taluka_code", sa.String(length=32), nullable=True),
            sa.Column("village_name", sa.String(length=150), nullable=True),
            sa.Column("village_code", sa.String(length=64), nullable=True),
            sa.Column("lgd_code", sa.String(length=64), nullable=True),
            sa.Column("source_feature_id", sa.String(length=128), nullable=False),
            sa.Column("source_provenance", sa.String(length=255), nullable=False),
            sa.Column("dataset_version", sa.String(length=64), nullable=False),
            sa.Column("publication_date", sa.Date(), nullable=True),
            sa.Column("effective_date", sa.Date(), nullable=True),
            sa.Column("licence", sa.String(length=200), nullable=False),
            sa.Column("geometry_geojson", sa.JSON(), nullable=False),
            sa.Column("geom", GeometryColumn("GEOMETRY", 4326), nullable=True),
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("dataset_id", "admin_level", "source_feature_id", name="uq_admin_boundary_dataset_feature"),
        )
        op.create_index("ix_admin_boundary_dataset_id", "maharashtra_admin_boundaries", ["dataset_id"])
        op.create_index("ix_admin_boundary_admin_level", "maharashtra_admin_boundaries", ["admin_level"])
        op.create_index(
            "ix_admin_boundary_hierarchy",
            "maharashtra_admin_boundaries",
            ["admin_level", "district_name", "taluka_name", "village_name"],
        )
        op.create_index("ix_admin_boundary_lgd_code", "maharashtra_admin_boundaries", ["lgd_code"])
        if is_postgres:
            op.execute("CREATE INDEX ix_admin_boundaries_geom_gist ON maharashtra_admin_boundaries USING GIST (geom)")

    # 4. Maharashtra 9 agro-climatic zones
    if not _has_table(inspector, "maharashtra_agro_climatic_zones"):
        op.create_table(
            "maharashtra_agro_climatic_zones",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "dataset_id",
                sa.String(length=36),
                sa.ForeignKey("spatial_datasets.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("zone_code", sa.String(length=16), nullable=False),
            sa.Column("zone_name", sa.String(length=160), nullable=False),
            sa.Column("zone_label", sa.String(length=200), nullable=False),
            sa.Column("source_feature_id", sa.String(length=128), nullable=False),
            sa.Column("source_provenance", sa.String(length=255), nullable=False),
            sa.Column("dataset_version", sa.String(length=64), nullable=False),
            sa.Column("publication_date", sa.Date(), nullable=True),
            sa.Column("effective_date", sa.Date(), nullable=True),
            sa.Column("licence", sa.String(length=200), nullable=False),
            sa.Column("geometry_geojson", sa.JSON(), nullable=False),
            sa.Column("geom", GeometryColumn("GEOMETRY", 4326), nullable=True),
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("dataset_id", "zone_code", "source_feature_id", name="uq_acz_dataset_zone_feature"),
        )
        op.create_index("ix_acz_dataset_id", "maharashtra_agro_climatic_zones", ["dataset_id"])
        op.create_index("ix_acz_zone_code", "maharashtra_agro_climatic_zones", ["zone_code"])
        if is_postgres:
            op.execute("CREATE INDEX ix_acz_geom_gist ON maharashtra_agro_climatic_zones USING GIST (geom)")

    # 5. Soil mapping units
    if not _has_table(inspector, "maharashtra_soil_mapping_units"):
        op.create_table(
            "maharashtra_soil_mapping_units",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "dataset_id",
                sa.String(length=36),
                sa.ForeignKey("spatial_datasets.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("unit_code", sa.String(length=64), nullable=False),
            sa.Column("unit_name", sa.String(length=200), nullable=False),
            sa.Column("soil_series", sa.String(length=150), nullable=True),
            sa.Column("texture_class", sa.String(length=100), nullable=True),
            sa.Column("depth_class", sa.String(length=100), nullable=True),
            sa.Column("drainage_class", sa.String(length=100), nullable=True),
            sa.Column("parent_material", sa.String(length=150), nullable=True),
            sa.Column("spatial_scale", sa.String(length=64), nullable=True),
            sa.Column("properties_json", sa.JSON(), nullable=True),
            sa.Column("source_feature_id", sa.String(length=128), nullable=False),
            sa.Column("source_provenance", sa.String(length=255), nullable=False),
            sa.Column("dataset_version", sa.String(length=64), nullable=False),
            sa.Column("publication_date", sa.Date(), nullable=True),
            sa.Column("effective_date", sa.Date(), nullable=True),
            sa.Column("licence", sa.String(length=200), nullable=False),
            sa.Column("geometry_geojson", sa.JSON(), nullable=False),
            sa.Column("geom", GeometryColumn("GEOMETRY", 4326), nullable=True),
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("dataset_id", "unit_code", "source_feature_id", name="uq_smu_dataset_unit_feature"),
        )
        op.create_index("ix_smu_dataset_id", "maharashtra_soil_mapping_units", ["dataset_id"])
        op.create_index("ix_smu_unit_code", "maharashtra_soil_mapping_units", ["unit_code"])
        if is_postgres:
            op.execute("CREATE INDEX ix_smu_geom_gist ON maharashtra_soil_mapping_units USING GIST (geom)")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    for tbl in (
        "maharashtra_soil_mapping_units",
        "maharashtra_agro_climatic_zones",
        "maharashtra_admin_boundaries",
        "spatial_datasets",
    ):
        if _has_table(inspector, tbl):
            op.drop_table(tbl)

    if _has_table(inspector, "farms"):
        farm_cols = _existing_cols(inspector, "farms")
        if bind.dialect.name == "postgresql" and "ix_farms_geom_gist" in _existing_indexes(inspector, "farms"):
            op.execute("DROP INDEX IF EXISTS ix_farms_geom_gist")
        with op.batch_alter_table("farms") as batch_op:
            for col in ("geom", "area_provenance", "declared_area_acres", "declared_area_hectares", "geometry_type"):
                if col in farm_cols:
                    batch_op.drop_column(col)
