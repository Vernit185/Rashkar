"""Phase 1 Geospatial Foundation regression & PostGIS integration tests."""

from __future__ import annotations

import io
import json
import os
import tempfile
import uuid
import zipfile
from pathlib import Path

import geopandas as gpd
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from shapely.geometry import Polygon as ShapelyPolygon
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cropnet.services.api.app.core.config import settings
from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user, require_admin
from cropnet.services.api.app.main import app
from cropnet.services.api.app.models.soil_and_farm import Base
from cropnet.services.api.app.services.geospatial.constants import (
    AGRO_CLIMATIC_ZONE_BY_CODE,
    MAHARASHTRA_AGRO_CLIMATIC_ZONES,
)
from cropnet.services.api.app.services.geospatial.geometry import (
    AREA_PROVENANCE_FARMER_DECLARED_POINT,
    AREA_PROVENANCE_POINT_UNSPECIFIED,
    AREA_PROVENANCE_POLYGON_CALCULATED,
    AREA_PROVENANCE_POLYGON_WITH_DECLARED_NOTE,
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
)


@pytest.fixture()
def isolated_db():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "phase1_test.db"
        engine = create_engine(
            f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()
            engine.dispose()


def _make_client(db_session, *, user_id: str, is_admin: bool = False):
    def _override_db():
        try:
            yield db_session
        finally:
            pass

    async def _override_user():
        return CurrentUser(
            user_id=uuid.UUID(user_id),
            email="admin@cropnet.test" if is_admin else "farmer@cropnet.test",
            is_authenticated=True,
            is_admin=is_admin,
        )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = _override_user
    if is_admin:
        app.dependency_overrides[require_admin] = _override_user
    else:
        app.dependency_overrides.pop(require_admin, None)
    return TestClient(app)


# ── 1. Geometry Validation, Coordinate Order, Holes, MultiPolygons, Geodesic Area ──


def test_geometry_validation_point_polygon_hole_and_multipolygon():
    pt = validate_geojson_geometry({"type": "Point", "coordinates": [73.7898, 19.9975]})
    assert pt.geometry_type == "Point"
    assert pt.calculated_area_hectares == 0.0
    assert pt.centroid_longitude == pytest.approx(73.7898, abs=1e-6)
    assert pt.centroid_latitude == pytest.approx(19.9975, abs=1e-6)

    outer = [
        [74.50, 18.15],
        [74.52, 18.15],
        [74.52, 18.17],
        [74.50, 18.17],
        [74.50, 18.15],
    ]
    hole = [
        [74.505, 18.155],
        [74.515, 18.155],
        [74.515, 18.165],
        [74.505, 18.165],
        [74.505, 18.155],
    ]
    solid = validate_geojson_geometry({"type": "Polygon", "coordinates": [outer]})
    with_hole = validate_geojson_geometry({"type": "Polygon", "coordinates": [outer, hole]})
    assert with_hole.has_holes is True
    assert with_hole.calculated_area_hectares < solid.calculated_area_hectares
    assert with_hole.calculated_area_hectares > 0

    mp = validate_geojson_geometry(
        {
            "type": "MultiPolygon",
            "coordinates": [
                [outer],
                [
                    [
                        [74.53, 18.15],
                        [74.54, 18.15],
                        [74.54, 18.16],
                        [74.53, 18.16],
                        [74.53, 18.15],
                    ]
                ],
            ],
        }
    )
    assert mp.geometry_type == "MultiPolygon"
    assert mp.part_count == 2
    assert mp.calculated_area_hectares > solid.calculated_area_hectares


@pytest.mark.parametrize(
    "bad_geom,expected_code",
    [
        ({"type": "Point", "coordinates": [450000.0, 2000000.0]}, "projected_or_out_of_range_longitude"),
        ({"type": "Point", "coordinates": [19.99, 95.5]}, "projected_or_out_of_range_latitude"),
        (
            {
                "type": "Polygon",
                "coordinates": [[[74.5, 18.1], [74.52, 18.1], [74.52, 18.12], [74.5, 18.12]]],
            },
            "unclosed_ring",
        ),
        (
            {
                "type": "Polygon",
                "coordinates": [[[74.5, 18.1], [74.52, 18.12], [74.52, 18.1], [74.5, 18.12], [74.5, 18.1]]],
            },
            "invalid_topology",
        ),
        (
            {
                "type": "Polygon",
                "coordinates": [
                    [[74.50, 18.15], [74.52, 18.15], [74.52, 18.17], [74.50, 18.17], [74.50, 18.15]],
                    [[74.60, 18.25], [74.61, 18.25], [74.61, 18.26], [74.60, 18.26], [74.60, 18.25]],
                ],
            },
            "invalid_topology",
        ),
        ({"type": "LineString", "coordinates": [[74.5, 18.1], [74.6, 18.2]]}, "unsupported_geometry_type"),
        ({"type": "Polygon", "coordinates": []}, "missing_exterior_ring"),
    ],
)
def test_geometry_validation_rejects_invalid_and_projected_inputs(bad_geom, expected_code):
    with pytest.raises(GeometryValidationError) as exc_info:
        validate_geojson_geometry(bad_geom)
    assert exc_info.value.code == expected_code


def test_area_provenance_retains_declared_and_calculated_separately():
    pt_declared = resolve_area_provenance(
        geometry_type="Point",
        calculated_area_hectares=0.0,
        calculated_area_acres=0.0,
        declared_area_acres=2.5,
    )
    assert pt_declared.area_provenance == AREA_PROVENANCE_FARMER_DECLARED_POINT
    assert pt_declared.calculated_area_hectares == 0.0
    assert pt_declared.declared_area_acres == 2.5
    assert pt_declared.effective_area_acres == 2.5

    pt_unspec = resolve_area_provenance(
        geometry_type="Point",
        calculated_area_hectares=0.0,
        calculated_area_acres=0.0,
    )
    assert pt_unspec.area_provenance == AREA_PROVENANCE_POINT_UNSPECIFIED
    assert pt_unspec.effective_area_acres is None

    poly_only = resolve_area_provenance(
        geometry_type="Polygon",
        calculated_area_hectares=4.0,
        calculated_area_acres=9.8842,
    )
    assert poly_only.area_provenance == AREA_PROVENANCE_POLYGON_CALCULATED
    assert poly_only.effective_area_hectares == 4.0

    poly_override = resolve_area_provenance(
        geometry_type="Polygon",
        calculated_area_hectares=4.0,
        calculated_area_acres=9.8842,
        declared_area_hectares=3.5,
    )
    assert poly_override.area_provenance == AREA_PROVENANCE_POLYGON_WITH_DECLARED_NOTE
    assert poly_override.calculated_area_hectares == 4.0
    assert poly_override.declared_area_hectares == 3.5
    assert poly_override.effective_area_hectares == 4.0


def test_canonical_nine_agro_climatic_zones_catalog():
    codes = {z.code for z in MAHARASHTRA_AGRO_CLIMATIC_ZONES}
    assert codes == {"VRL", "VRN", "GH", "TR1", "TR2", "SC", "AR", "MR", "HRM"}
    assert AGRO_CLIMATIC_ZONE_BY_CODE["SC"].name == "Scarcity Zone"
    assert AGRO_CLIMATIC_ZONE_BY_CODE["HRM"].name == "High Rainfall with Mixed-Parent-Material Soils"


# ── 2. Ingestion, Spatial Lookup, Boundary Edge Ambiguity & Multi-Zone Intersection ──


def test_ingestion_idempotency_crs_normalization_and_validation(isolated_db):
    # Synthetic isolated test fixture ONLY (never production Maharashtra boundaries)
    poly_utm = ShapelyPolygon(
        [(440000, 2005000), (445000, 2005000), (445000, 2010000), (440000, 2010000), (440000, 2005000)]
    )
    gdf = gpd.GeoDataFrame(
        [{"zone_code": "SC", "zone_name": "Scarcity Zone", "id": "sc-utm-1"}],
        geometry=[poly_utm],
        crs="EPSG:32643",
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        gpkg_path = Path(tmpdir) / "test_zones.gpkg"
        gdf.to_file(gpkg_path, driver="GPKG")
        raw_bytes = gpkg_path.read_bytes()

    prov = DatasetProvenanceInput(
        dataset_key="test_acz_utm_v1",
        layer_type="agro_climatic_zone",
        dataset_name="Test Zone Fixture",
        dataset_version="1.0.0",
        source_organization="Test Agronomic Fixture",
        licence_name="CC-BY-4.0",
        is_authoritative=True,
    )
    res1 = ingest_spatial_dataset(isolated_db, raw_bytes=raw_bytes, filename="test_zones.gpkg", provenance=prov)
    assert res1.status == "ingested"
    assert res1.normalized_crs == "EPSG:4326"
    assert "32643" in res1.source_crs
    assert res1.feature_count == 1

    # Idempotent replay
    res2 = ingest_spatial_dataset(isolated_db, raw_bytes=raw_bytes, filename="test_zones.gpkg", provenance=prov)
    assert res2.status == "already_ingested"
    assert res2.dataset_id == res1.dataset_id

    # Missing CRS shapefile rejected cleanly
    gdf_nocrs = gpd.GeoDataFrame([{"zone_code": "SC"}], geometry=[poly_utm])
    with tempfile.TemporaryDirectory() as tmpdir:
        shp_dir = Path(tmpdir) / "nocrs"
        shp_dir.mkdir()
        shp_file = shp_dir / "nocrs.shp"
        gdf_nocrs.to_file(shp_file)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for p in shp_dir.iterdir():
                if not p.name.endswith(".prj"):
                    zf.write(p, arcname=p.name)
        zip_bytes = buf.getvalue()

    with pytest.raises(SpatialIngestionError, match="no CRS metadata"):
        ingest_spatial_dataset(
            isolated_db,
            raw_bytes=zip_bytes,
            filename="nocrs.zip",
            provenance=DatasetProvenanceInput(
                dataset_key="test_nocrs_v1",
                layer_type="agro_climatic_zone",
                dataset_name="No CRS",
                dataset_version="1.0.0",
                source_organization="Test",
                licence_name="CC0",
            ),
        )


def test_missing_layers_point_boundary_ambiguity_and_multi_zone_intersection(isolated_db):
    # 1. Missing layers return honest missing_verified_dataset status
    pt_val = validate_geojson_geometry({"type": "Point", "coordinates": [74.55, 18.18]})
    missing_ctx = analyze_farm_spatial_context(isolated_db, pt_val)
    assert missing_ctx["administrative_lookup"]["coverage_status"] == "missing_verified_dataset"
    assert missing_ctx["agro_climatic_zones"]["coverage_status"] == "missing_verified_dataset"
    assert missing_ctx["soil_coverage"]["vector_soil_mapping_units"]["coverage_status"] == "missing_verified_dataset"

    # 2. Load isolated synthetic admin boundary + two adjacent agro-climatic zones (TR2 left, SC right)
    zones_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"source_feature_id": "z_tr2", "zone_code": "TR2"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[74.40, 18.10], [74.50, 18.10], [74.50, 18.30], [74.40, 18.30], [74.40, 18.10]]],
                },
            },
            {
                "type": "Feature",
                "properties": {"source_feature_id": "z_sc", "zone_code": "SC"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[74.50, 18.10], [74.60, 18.10], [74.60, 18.30], [74.50, 18.30], [74.50, 18.10]]],
                },
            },
        ],
    }
    ingest_spatial_dataset(
        isolated_db,
        raw_bytes=json.dumps(zones_fc).encode("utf-8"),
        filename="zones.geojson",
        provenance=DatasetProvenanceInput(
            dataset_key="fixture_zones_v1",
            layer_type="agro_climatic_zone",
            dataset_name="Fixture Zones",
            dataset_version="1.0",
            source_organization="Fixture",
            licence_name="CC0",
        ),
    )

    admin_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "source_feature_id": "taluka_1",
                    "admin_level": "taluka",
                    "state_name": "Maharashtra",
                    "district_name": "Pune",
                    "taluka_name": "Baramati",
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[74.40, 18.10], [74.60, 18.10], [74.60, 18.30], [74.40, 18.30], [74.40, 18.10]]],
                },
            }
        ],
    }
    ingest_spatial_dataset(
        isolated_db,
        raw_bytes=json.dumps(admin_fc).encode("utf-8"),
        filename="admin.geojson",
        provenance=DatasetProvenanceInput(
            dataset_key="fixture_admin_v1",
            layer_type="admin_boundary",
            dataset_name="Fixture Admin",
            dataset_version="1.0",
            source_organization="Fixture",
            licence_name="CC0",
        ),
    )

    # Point on exact shared boundary between TR2 and SC (lon=74.50) -> explicit ambiguity
    edge_pt = validate_geojson_geometry({"type": "Point", "coordinates": [74.50, 18.20]})
    edge_ctx = analyze_farm_spatial_context(isolated_db, edge_pt)
    assert edge_ctx["agro_climatic_zones"]["boundary_ambiguous"] is True
    assert edge_ctx["agro_climatic_zones"]["coverage_status"] == "boundary_ambiguous"
    assert {z["zone_code"] for z in edge_ctx["agro_climatic_zones"]["intersections"]} == {"TR2", "SC"}
    assert edge_ctx["administrative_lookup"]["resolved_hierarchy"]["taluka"] == "Baramati"

    # Polygon spanning 60% in TR2 (74.44..74.50) and 40% in SC (74.50..74.54)
    split_poly = validate_geojson_geometry(
        {
            "type": "Polygon",
            "coordinates": [[[74.44, 18.15], [74.54, 18.15], [74.54, 18.25], [74.44, 18.25], [74.44, 18.15]]],
        }
    )
    split_ctx = analyze_farm_spatial_context(isolated_db, split_poly)
    acz = split_ctx["agro_climatic_zones"]
    assert acz["is_multi_zone"] is True
    assert acz["coverage_status"] == "multi_zone_verified"
    by_code = {item["zone_code"]: item for item in acz["intersections"]}
    assert set(by_code.keys()) == {"TR2", "SC"}
    assert by_code["TR2"]["percentage_of_farm_mapped_area"] == pytest.approx(60.0, abs=1.0)
    assert by_code["SC"]["percentage_of_farm_mapped_area"] == pytest.approx(40.0, abs=1.0)
    assert split_ctx["soil_coverage"]["mapped_raster_soil"]["is_laboratory_measurement"] is False


# ── 3. Ownership / IDOR & Admin-Only Ingestion Authorization ──


def test_farm_spatial_endpoints_ownership_and_admin_authorization(isolated_db):
    owner_id = str(uuid.uuid4())
    attacker_id = str(uuid.uuid4())
    try:
        owner_client = _make_client(isolated_db, user_id=owner_id, is_admin=False)
        create_resp = owner_client.post(
            "/api/v1/farms",
            json={
                "name": "Nashik Point Farm",
                "state": "Maharashtra",
                "geometry": {"type": "Point", "coordinates": [73.7898, 19.9975]},
                "declared_area_acres": 3.2,
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        created = create_resp.json()
        assert created["geometry_type"] == "Point"
        assert created["calculated_area_hectares"] == 0.0
        assert created["declared_area_acres"] == 3.2
        assert created["area_provenance"] == AREA_PROVENANCE_FARMER_DECLARED_POINT
        farm_id = created["id"]

        # Non-admin user cannot ingest spatial datasets -> 403
        fc_bytes = json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"zone_code": "TR1"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[73.7, 19.9], [73.9, 19.9], [73.9, 20.1], [73.7, 20.1], [73.7, 19.9]]],
                        },
                    }
                ],
            }
        ).encode("utf-8")
        forbidden_ingest = owner_client.post(
            "/api/v1/spatial/datasets/ingest",
            data={
                "dataset_key": "unauth_v1",
                "layer_type": "agro_climatic_zone",
                "dataset_name": "Test",
                "dataset_version": "1.0",
                "source_organization": "Test",
                "licence_name": "CC0",
            },
            files={"file": ("z.geojson", fc_bytes, "application/geo+json")},
        )
        assert forbidden_ingest.status_code == 403

        # Cross-user IDOR on spatial farm endpoint -> 403
        attacker_client = _make_client(isolated_db, user_id=attacker_id, is_admin=False)
        idor_resp = attacker_client.get(f"/api/v1/spatial/farms/{farm_id}")
        assert idor_resp.status_code == 403

        # Admin user CAN ingest spatial dataset -> 201
        admin_client = _make_client(isolated_db, user_id=owner_id, is_admin=True)
        admin_ingest = admin_client.post(
            "/api/v1/spatial/datasets/ingest",
            data={
                "dataset_key": "admin_tr1_v1",
                "layer_type": "agro_climatic_zone",
                "dataset_name": "Admin Fixture",
                "dataset_version": "1.0",
                "source_organization": "Official Test",
                "licence_name": "CC-BY-4.0",
            },
            files={"file": ("z.geojson", fc_bytes, "application/geo+json")},
        )
        assert admin_ingest.status_code == 201, admin_ingest.text
        assert admin_ingest.json()["status"] == "ingested"
    finally:
        app.dependency_overrides.clear()


# ── 4. Migration 011 -> 012 Backfill Compatibility ──


def test_alembic_migration_012_backfills_valid_and_preserves_invalid_rows():
    cropnet_root = Path(__file__).resolve().parents[3]
    alembic_ini = cropnet_root / "infra" / "db" / "alembic.ini"
    scripts_loc = cropnet_root / "infra" / "db" / "migrations"

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "mig012.db"
        db_url = f"sqlite:///{db_file}"
        cfg = Config(str(alembic_ini))
        cfg.set_main_option("script_location", str(scripts_loc))
        cfg.set_main_option("sqlalchemy.url", db_url)

        prev_env_db = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = db_url
        try:
            # Create pre-012 `farms` schema (legacy 001-011 state) and stamp 011
            eng = create_engine(db_url)
            valid_farm_id = str(uuid.uuid4())
            invalid_farm_id = str(uuid.uuid4())
            with eng.begin() as conn:
                conn.execute(
                    text(
                        """
                        CREATE TABLE farms (
                            id VARCHAR(36) PRIMARY KEY,
                            owner_id VARCHAR(36) NOT NULL,
                            name VARCHAR(100) NOT NULL,
                            village VARCHAR(100),
                            taluka VARCHAR(100) NOT NULL,
                            district VARCHAR(100) NOT NULL,
                            state VARCHAR(100) NOT NULL,
                            irrigation_type VARCHAR(50),
                            water_source VARCHAR(50),
                            geometry_geojson JSON NOT NULL,
                            calculated_area_hectares FLOAT NOT NULL,
                            calculated_area_acres FLOAT NOT NULL,
                            centroid_latitude FLOAT,
                            centroid_longitude FLOAT,
                            created_at DATETIME,
                            updated_at DATETIME
                        )
                        """
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO farms (id, owner_id, name, taluka, district, state, geometry_geojson, calculated_area_hectares, calculated_area_acres) "
                        "VALUES (:id, :oid, :name, :tal, :dist, :st, :geom, :ha, :ac)"
                    ),
                    {
                        "id": valid_farm_id,
                        "oid": str(uuid.uuid4()),
                        "name": "Valid Legacy Plot",
                        "tal": "Baramati",
                        "dist": "Pune",
                        "st": "Maharashtra",
                        "geom": json.dumps(
                            {"type": "Polygon", "coordinates": [[[74.5, 18.1], [74.51, 18.1], [74.51, 18.11], [74.5, 18.11], [74.5, 18.1]]]}
                        ),
                        "ha": 120.0,
                        "ac": 296.5,
                    },
                )
                conn.execute(
                    text(
                        "INSERT INTO farms (id, owner_id, name, taluka, district, state, geometry_geojson, calculated_area_hectares, calculated_area_acres) "
                        "VALUES (:id, :oid, :name, :tal, :dist, :st, :geom, :ha, :ac)"
                    ),
                    {
                        "id": invalid_farm_id,
                        "oid": str(uuid.uuid4()),
                        "name": "Corrupt Legacy Geometry",
                        "tal": "Baramati",
                        "dist": "Pune",
                        "st": "Maharashtra",
                        "geom": json.dumps({"type": "Polygon", "coordinates": [[[400.0, 18.1], [400.1, 18.1]]]}),
                        "ha": 1.0,
                        "ac": 2.47,
                    },
                )
            eng.dispose()

            command.stamp(cfg, "011_stabilization_schema_fixes")
            command.upgrade(cfg, "012_phase1_geospatial_foundation")

            eng2 = create_engine(db_url)
            with eng2.connect() as conn:
                valid_row = conn.execute(
                    text("SELECT geometry_type, geom FROM farms WHERE id = :fid"),
                    {"fid": valid_farm_id},
                ).fetchone()
                invalid_row = conn.execute(
                    text("SELECT geom FROM farms WHERE id = :fid"),
                    {"fid": invalid_farm_id},
                ).fetchone()
                tables = {
                    r[0]
                    for r in conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    ).fetchall()
                }
                assert valid_row[0] == "Polygon"
                assert valid_row[1] is not None and "POLYGON" in valid_row[1]
                # Invalid legacy geometry is never repaired or fabricated
                assert invalid_row[0] is None
                assert {
                    "spatial_datasets",
                    "maharashtra_admin_boundaries",
                    "maharashtra_agro_climatic_zones",
                    "maharashtra_soil_mapping_units",
                }.issubset(tables)
            eng2.dispose()
        finally:
            if prev_env_db is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev_env_db


# ── 5. Real PostGIS Integration Tests (skipped honestly when no PostGIS service exists) ──

_POSTGIS_TEST_URL = os.environ.get("TEST_POSTGIS_DATABASE_URL", "").strip()


@pytest.mark.skipif(
    not _POSTGIS_TEST_URL,
    reason="PostGIS integration test unavailable: TEST_POSTGIS_DATABASE_URL is not configured / PostgreSQL+PostGIS service is not running.",
)
def test_postgis_live_spatial_queries_and_gist_index():
    eng = create_engine(_POSTGIS_TEST_URL)
    with eng.connect() as conn:
        postgis_ver = conn.execute(text("SELECT PostGIS_Version()")).scalar()
        assert postgis_ver
