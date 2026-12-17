"""Authoritative PostGIS spatial lookup, multi-zone intersection, and soil layer coverage service."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from shapely.geometry import Point, Polygon, shape
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.geospatial import (
    AdministrativeBoundaryModel,
    AgroClimaticZoneModel,
    SoilMappingUnitModel,
    SpatialDatasetRegistryModel,
)
from cropnet.services.api.app.services.geospatial.constants import (
    ACRES_PER_HECTARE,
    BOUNDARY_AMBIGUITY_BUFFER_DEGREES,
    SQ_METERS_PER_HECTARE,
    WGS84_SRID,
)
from cropnet.services.api.app.services.geospatial.geometry import (
    ValidatedGeometry,
    calculate_geodesic_area_hectares,
)
from cropnet.services.api.app.services.soil_providers.soilgrids import SoilGridsProvider

logger = logging.getLogger(__name__)


def _is_postgres(db: Session) -> bool:
    bind = db.get_bind()
    return bool(bind is not None and bind.dialect.name == "postgresql")


def _engine_label(db: Session) -> str:
    return "postgis" if _is_postgres(db) else "sqlite_shapely_test_compat"


def _row_to_shapely(row: Any) -> Any:
    return shape(row.geometry_geojson)


def resolve_admin_hierarchy(db: Session, validated: ValidatedGeometry) -> Dict[str, Any]:
    """Resolve state/district/taluka/village strictly from verified vector boundaries."""
    use_postgis = _is_postgres(db)
    levels = ("state", "district", "taluka", "village")
    resolved: Dict[str, Optional[str]] = {lvl: None for lvl in levels}
    level_statuses: Dict[str, str] = {}
    candidates: List[Dict[str, Any]] = []
    boundary_ambiguous = False

    for lvl in levels:
        has_layer = (
            db.query(AdministrativeBoundaryModel.id)
            .filter(AdministrativeBoundaryModel.admin_level == lvl, AdministrativeBoundaryModel.is_verified.is_(True))
            .first()
            is not None
        )
        if not has_layer:
            level_statuses[lvl] = "missing_verified_dataset"
            continue

        matched_rows: List[Any] = []
        near_rows: List[Any] = []

        if use_postgis:
            farm_sql = func.ST_GeomFromText(validated.wkt, WGS84_SRID)
            matched_rows = (
                db.query(AdministrativeBoundaryModel)
                .filter(
                    AdministrativeBoundaryModel.admin_level == lvl,
                    AdministrativeBoundaryModel.is_verified.is_(True),
                    func.ST_Covers(AdministrativeBoundaryModel.geom, farm_sql),
                )
                .all()
            )
            near_rows = (
                db.query(AdministrativeBoundaryModel)
                .filter(
                    AdministrativeBoundaryModel.admin_level == lvl,
                    AdministrativeBoundaryModel.is_verified.is_(True),
                    func.ST_Intersects(AdministrativeBoundaryModel.geom, farm_sql)
                    | func.ST_DWithin(AdministrativeBoundaryModel.geom, farm_sql, BOUNDARY_AMBIGUITY_BUFFER_DEGREES),
                )
                .all()
            )
        else:
            all_rows = (
                db.query(AdministrativeBoundaryModel)
                .filter(
                    AdministrativeBoundaryModel.admin_level == lvl,
                    AdministrativeBoundaryModel.is_verified.is_(True),
                )
                .all()
            )
            for row in all_rows:
                poly = _row_to_shapely(row)
                if poly.covers(validated.shapely_geom):
                    matched_rows.append(row)
                if poly.intersects(validated.shapely_geom) or (
                    poly.distance(validated.shapely_geom) <= BOUNDARY_AMBIGUITY_BUFFER_DEGREES
                ):
                    near_rows.append(row)

        if len(near_rows) > 1 or (not matched_rows and len(near_rows) >= 1):
            boundary_ambiguous = True
            level_statuses[lvl] = "boundary_ambiguous"
            for row in near_rows:
                candidates.append(
                    {
                        "admin_level": lvl,
                        "state": row.state_name,
                        "district": row.district_name,
                        "taluka": row.taluka_name,
                        "village": row.village_name,
                        "lgd_code": row.lgd_code,
                        "source_provenance": row.source_provenance,
                        "dataset_version": row.dataset_version,
                        "licence": row.licence,
                    }
                )
        elif len(matched_rows) == 1:
            row = matched_rows[0]
            # Check edge proximity for Point even if inside single boundary
            if validated.geometry_type == "Point":
                edge_dist = (
                    db.execute(
                        text(
                            "SELECT ST_Distance(ST_Boundary(geom), ST_GeomFromText(:wkt, 4326)) "
                            "FROM maharashtra_admin_boundaries WHERE id = :bid"
                        ),
                        {"wkt": validated.wkt, "bid": row.id},
                    ).scalar()
                    if use_postgis
                    else _row_to_shapely(row).boundary.distance(validated.shapely_geom)
                )
                if edge_dist is not None and float(edge_dist) <= BOUNDARY_AMBIGUITY_BUFFER_DEGREES:
                    boundary_ambiguous = True
                    level_statuses[lvl] = "boundary_near_edge"
                else:
                    level_statuses[lvl] = "verified_exact"
            else:
                level_statuses[lvl] = "verified_exact"

            if lvl == "state":
                resolved["state"] = row.state_name
            elif lvl == "district":
                resolved["district"] = row.district_name
            elif lvl == "taluka":
                resolved["taluka"] = row.taluka_name
            elif lvl == "village":
                resolved["village"] = row.village_name
            candidates.append(
                {
                    "admin_level": lvl,
                    "state": row.state_name,
                    "district": row.district_name,
                    "taluka": row.taluka_name,
                    "village": row.village_name,
                    "lgd_code": row.lgd_code,
                    "source_provenance": row.source_provenance,
                    "dataset_version": row.dataset_version,
                    "licence": row.licence,
                }
            )
        else:
            level_statuses[lvl] = "outside_verified_coverage"

    any_verified = any(v in ("verified_exact", "boundary_near_edge", "boundary_ambiguous") for v in level_statuses.values())
    all_missing = all(v == "missing_verified_dataset" for v in level_statuses.values())
    overall_status = (
        "missing_verified_dataset"
        if all_missing
        else ("boundary_ambiguous" if boundary_ambiguous else ("verified_partial" if any_verified else "outside_verified_coverage"))
    )

    return {
        "coverage_status": overall_status,
        "is_authoritative_postgis": use_postgis,
        "spatial_query_engine": _engine_label(db),
        "resolved_hierarchy": resolved,
        "level_statuses": level_statuses,
        "boundary_ambiguous": boundary_ambiguous,
        "candidates": candidates,
        "note": (
            "Authoritative Maharashtra administrative boundary vector datasets are not yet loaded."
            if all_missing
            else (
                "Farm geometry touches or falls near an administrative boundary; multiple candidates returned without arbitrary assignment."
                if boundary_ambiguous
                else None
            )
        ),
    }


def resolve_agro_climatic_zones(db: Session, validated: ValidatedGeometry) -> Dict[str, Any]:
    """Compute PostGIS point-in-zone or polygon ST_Intersection with geodesic area breakdown."""
    use_postgis = _is_postgres(db)
    has_layer = (
        db.query(AgroClimaticZoneModel.id).filter(AgroClimaticZoneModel.is_verified.is_(True)).first() is not None
    )
    if not has_layer:
        return {
            "coverage_status": "missing_verified_dataset",
            "is_authoritative_postgis": use_postgis,
            "spatial_query_engine": _engine_label(db),
            "is_multi_zone": False,
            "boundary_ambiguous": False,
            "total_farm_area_hectares": validated.calculated_area_hectares,
            "mapped_area_hectares": 0.0,
            "unmapped_area_hectares": validated.calculated_area_hectares,
            "mapped_coverage_percent": 0.0,
            "intersections": [],
            "overall_summary": (
                "Maharashtra 9 Agro-Climatic Zone vector layer is not loaded. "
                "Zone assignment is withheld rather than approximated."
            ),
        }

    intersections: List[Dict[str, Any]] = []
    boundary_ambiguous = False

    if validated.geometry_type == "Point":
        if use_postgis:
            farm_sql = func.ST_GeomFromText(validated.wkt, WGS84_SRID)
            near_rows = (
                db.query(AgroClimaticZoneModel)
                .filter(
                    AgroClimaticZoneModel.is_verified.is_(True),
                    func.ST_DWithin(AgroClimaticZoneModel.geom, farm_sql, BOUNDARY_AMBIGUITY_BUFFER_DEGREES),
                )
                .all()
            )
            exact_rows = (
                db.query(AgroClimaticZoneModel)
                .filter(
                    AgroClimaticZoneModel.is_verified.is_(True),
                    func.ST_Covers(AgroClimaticZoneModel.geom, farm_sql),
                )
                .all()
            )
        else:
            all_zones = db.query(AgroClimaticZoneModel).filter(AgroClimaticZoneModel.is_verified.is_(True)).all()
            exact_rows = []
            near_rows = []
            for z in all_zones:
                zpoly = _row_to_shapely(z)
                if zpoly.covers(validated.shapely_geom):
                    exact_rows.append(z)
                if zpoly.distance(validated.shapely_geom) <= BOUNDARY_AMBIGUITY_BUFFER_DEGREES:
                    near_rows.append(z)

        distinct_zone_codes = {z.zone_code for z in near_rows}
        if len(distinct_zone_codes) > 1:
            boundary_ambiguous = True
            target_rows = near_rows
        else:
            target_rows = exact_rows or near_rows
            if len(target_rows) == 1:
                z = target_rows[0]
                edge_dist = (
                    db.execute(
                        text(
                            "SELECT ST_Distance(ST_Boundary(geom), ST_GeomFromText(:wkt, 4326)) "
                            "FROM maharashtra_agro_climatic_zones WHERE id = :zid"
                        ),
                        {"wkt": validated.wkt, "zid": z.id},
                    ).scalar()
                    if use_postgis
                    else _row_to_shapely(z).boundary.distance(validated.shapely_geom)
                )
                if edge_dist is not None and float(edge_dist) <= BOUNDARY_AMBIGUITY_BUFFER_DEGREES:
                    boundary_ambiguous = True

        for z in target_rows:
            is_covering = z in exact_rows
            intersections.append(
                {
                    "zone_code": z.zone_code,
                    "zone_name": z.zone_name,
                    "zone_label": z.zone_label,
                    "area_hectares": 0.0,
                    "area_acres": 0.0,
                    "percentage_of_farm_mapped_area": 100.0 if (is_covering and not boundary_ambiguous) else None,
                    "containment_status": "boundary_ambiguous_candidate" if boundary_ambiguous else "point_covered",
                    "source_provenance": z.source_provenance,
                    "dataset_version": z.dataset_version,
                    "licence": z.licence,
                }
            )

        if not intersections:
            status_val = "outside_verified_coverage"
            summary = "Point coordinates fall outside verified Maharashtra agro-climatic zone polygons."
        elif boundary_ambiguous:
            status_val = "boundary_ambiguous"
            summary = (
                "Farm point lies on or within boundary tolerance of multiple agro-climatic zones; "
                "all candidate zones are returned explicitly without arbitrary selection."
            )
        else:
            status_val = "verified"
            summary = f"Point covered by {intersections[0]['zone_label']}."

        return {
            "coverage_status": status_val,
            "is_authoritative_postgis": use_postgis,
            "spatial_query_engine": _engine_label(db),
            "is_multi_zone": False,
            "boundary_ambiguous": boundary_ambiguous,
            "total_farm_area_hectares": 0.0,
            "mapped_area_hectares": 0.0,
            "unmapped_area_hectares": 0.0,
            "mapped_coverage_percent": 100.0 if intersections and not boundary_ambiguous else 0.0,
            "intersections": intersections,
            "overall_summary": summary,
        }

    # Polygon or MultiPolygon: Full ST_Intersection + geodesic area (never centroid)
    zone_areas: Dict[str, Dict[str, Any]] = {}
    if use_postgis:
        sql = text(
            """
            SELECT
                z.zone_code,
                z.zone_name,
                z.zone_label,
                z.source_provenance,
                z.dataset_version,
                z.licence,
                COALESCE(SUM(ST_Area(ST_Intersection(z.geom, ST_GeomFromText(:wkt, 4326))::geography)), 0.0) AS inter_sqm
            FROM maharashtra_agro_climatic_zones z
            WHERE z.is_verified = true
              AND ST_Intersects(z.geom, ST_GeomFromText(:wkt, 4326))
            GROUP BY z.zone_code, z.zone_name, z.zone_label, z.source_provenance, z.dataset_version, z.licence
            """
        )
        rows = db.execute(sql, {"wkt": validated.wkt}).fetchall()
        for r in rows:
            ha = float(r.inter_sqm or 0.0) / SQ_METERS_PER_HECTARE
            if ha > 0.0:
                zone_areas[r.zone_code] = {
                    "zone_code": r.zone_code,
                    "zone_name": r.zone_name,
                    "zone_label": r.zone_label,
                    "area_hectares": ha,
                    "source_provenance": r.source_provenance,
                    "dataset_version": r.dataset_version,
                    "licence": r.licence,
                }
    else:
        all_zones = db.query(AgroClimaticZoneModel).filter(AgroClimaticZoneModel.is_verified.is_(True)).all()
        for z in all_zones:
            zpoly = _row_to_shapely(z)
            if not zpoly.intersects(validated.shapely_geom):
                continue
            inter = zpoly.intersection(validated.shapely_geom)
            if inter.is_empty or inter.geom_type in ("Point", "MultiPoint", "LineString", "MultiLineString"):
                continue
            if inter.geom_type == "GeometryCollection":
                area_ha = sum(
                    calculate_geodesic_area_hectares(g)
                    for g in inter.geoms
                    if g.geom_type in ("Polygon", "MultiPolygon")
                )
            else:
                area_ha = calculate_geodesic_area_hectares(inter)
            if area_ha <= 0.0:
                continue
            if z.zone_code not in zone_areas:
                zone_areas[z.zone_code] = {
                    "zone_code": z.zone_code,
                    "zone_name": z.zone_name,
                    "zone_label": z.zone_label,
                    "area_hectares": 0.0,
                    "source_provenance": z.source_provenance,
                    "dataset_version": z.dataset_version,
                    "licence": z.licence,
                }
            zone_areas[z.zone_code]["area_hectares"] += area_ha

    farm_ha = max(validated.calculated_area_hectares, 0.0)
    mapped_ha = sum(v["area_hectares"] for v in zone_areas.values())
    denominator = mapped_ha if mapped_ha > 0 else farm_ha

    for item in sorted(zone_areas.values(), key=lambda x: (-x["area_hectares"], x["zone_code"])):
        ha = round(item["area_hectares"], 4)
        ac = round(ha * ACRES_PER_HECTARE, 4)
        pct = round((item["area_hectares"] / denominator) * 100.0, 2) if denominator > 0 else 0.0
        intersections.append(
            {
                "zone_code": item["zone_code"],
                "zone_name": item["zone_name"],
                "zone_label": item["zone_label"],
                "area_hectares": ha,
                "area_acres": ac,
                "percentage_of_farm_mapped_area": pct,
                "containment_status": "full_polygon" if len(zone_areas) == 1 else "multi_zone_intersection",
                "source_provenance": item["source_provenance"],
                "dataset_version": item["dataset_version"],
                "licence": item["licence"],
            }
        )

    is_multi = len(intersections) > 1
    if is_multi:
        boundary_ambiguous = True
    unmapped_ha = round(max(farm_ha - mapped_ha, 0.0), 4)
    mapped_pct = round(min((mapped_ha / farm_ha) * 100.0, 100.0), 2) if farm_ha > 0 and mapped_ha > 0 else 0.0

    if not intersections:
        status_val = "outside_verified_coverage"
        summary = "Farm polygon does not intersect any verified Maharashtra agro-climatic zone polygons."
    elif is_multi:
        parts_txt = ", ".join(
            f"{i['zone_code']} ({i['percentage_of_farm_mapped_area']}%)" for i in intersections
        )
        status_val = "multi_zone_verified"
        summary = f"Farm spans {len(intersections)} agro-climatic zones: {parts_txt}."
    else:
        status_val = "verified" if unmapped_ha <= 0.05 else "partial_coverage"
        summary = f"Farm falls inside {intersections[0]['zone_label']} ({mapped_pct}% mapped coverage)."

    return {
        "coverage_status": status_val,
        "is_authoritative_postgis": use_postgis,
        "spatial_query_engine": _engine_label(db),
        "is_multi_zone": is_multi,
        "boundary_ambiguous": boundary_ambiguous,
        "total_farm_area_hectares": round(farm_ha, 4),
        "mapped_area_hectares": round(mapped_ha, 4),
        "unmapped_area_hectares": unmapped_ha,
        "mapped_coverage_percent": mapped_pct,
        "intersections": intersections,
        "overall_summary": summary,
    }


def resolve_soil_layer_coverage(
    db: Session,
    validated: ValidatedGeometry,
    *,
    include_live_raster: bool = False,
) -> Dict[str, Any]:
    """Connect soil mapping units and mapped raster providers strictly by resolution and semantics."""
    use_postgis = _is_postgres(db)
    has_smu_layer = (
        db.query(SoilMappingUnitModel.id).filter(SoilMappingUnitModel.is_verified.is_(True)).first() is not None
    )

    smu_intersections: List[Dict[str, Any]] = []
    if has_smu_layer:
        if validated.geometry_type == "Point":
            if use_postgis:
                farm_sql = func.ST_GeomFromText(validated.wkt, WGS84_SRID)
                rows = (
                    db.query(SoilMappingUnitModel)
                    .filter(
                        SoilMappingUnitModel.is_verified.is_(True),
                        func.ST_Covers(SoilMappingUnitModel.geom, farm_sql),
                    )
                    .all()
                )
            else:
                rows = [
                    r
                    for r in db.query(SoilMappingUnitModel).filter(SoilMappingUnitModel.is_verified.is_(True)).all()
                    if _row_to_shapely(r).covers(validated.shapely_geom)
                ]
            for r in rows:
                smu_intersections.append(
                    {
                        "unit_code": r.unit_code,
                        "unit_name": r.unit_name,
                        "soil_series": r.soil_series,
                        "texture_class": r.texture_class,
                        "depth_class": r.depth_class,
                        "drainage_class": r.drainage_class,
                        "spatial_scale": r.spatial_scale,
                        "area_hectares": 0.0,
                        "percentage_of_farm_mapped_area": 100.0,
                        "source_provenance": r.source_provenance,
                        "dataset_version": r.dataset_version,
                        "licence": r.licence,
                        "is_laboratory_measurement": False,
                    }
                )
        else:
            all_smus = db.query(SoilMappingUnitModel).filter(SoilMappingUnitModel.is_verified.is_(True)).all()
            total_ha = max(validated.calculated_area_hectares, 0.0)
            for r in all_smus:
                if use_postgis:
                    inter_sqm = db.execute(
                        text(
                            "SELECT COALESCE(ST_Area(ST_Intersection(geom, ST_GeomFromText(:wkt, 4326))::geography), 0.0) "
                            "FROM maharashtra_soil_mapping_units WHERE id = :sid AND ST_Intersects(geom, ST_GeomFromText(:wkt, 4326))"
                        ),
                        {"wkt": validated.wkt, "sid": r.id},
                    ).scalar()
                    area_ha = float(inter_sqm or 0.0) / SQ_METERS_PER_HECTARE
                else:
                    poly = _row_to_shapely(r)
                    if not poly.intersects(validated.shapely_geom):
                        continue
                    inter = poly.intersection(validated.shapely_geom)
                    if inter.is_empty or inter.geom_type in ("Point", "MultiPoint", "LineString", "MultiLineString"):
                        continue
                    area_ha = calculate_geodesic_area_hectares(inter)
                if area_ha > 0.0:
                    smu_intersections.append(
                        {
                            "unit_code": r.unit_code,
                            "unit_name": r.unit_name,
                            "soil_series": r.soil_series,
                            "texture_class": r.texture_class,
                            "depth_class": r.depth_class,
                            "drainage_class": r.drainage_class,
                            "spatial_scale": r.spatial_scale,
                            "area_hectares": round(area_ha, 4),
                            "percentage_of_farm_mapped_area": round((area_ha / total_ha) * 100.0, 2) if total_ha > 0 else 0.0,
                            "source_provenance": r.source_provenance,
                            "dataset_version": r.dataset_version,
                            "licence": r.licence,
                            "is_laboratory_measurement": False,
                        }
                    )

    # SoilGrids 250m resolution adequacy check
    # 1 SoilGrids 250m pixel covers ~6.25 hectares (250m x 250m = 62,500 sqm).
    area_ha = validated.calculated_area_hectares
    if validated.geometry_type == "Point":
        sg_resolution_note = (
            "Point geometry falls within a single 250m x 250m (6.25 ha) SoilGrids grid cell; "
            "mapped estimate reflects regional digital soil mapping, NOT a field-level lab test."
        )
    elif area_ha < 6.25:
        sg_resolution_note = (
            f"Farm area ({area_ha:.2f} ha) is smaller than one SoilGrids 250m cell (6.25 ha); "
            "treat mapped SoilGrids estimates as coarse spatial context only, NOT farm-level lab measurements."
        )
    else:
        sg_resolution_note = (
            f"Farm area ({area_ha:.2f} ha) spans multiple 250m SoilGrids cells; "
            "values remain modeled predictions with uncertainty, distinct from Soil Health Card / lab measurements."
        )

    raster_observation: Dict[str, Any] = {
        "provider": "ISRIC SoilGrids 2.0",
        "spatial_resolution": "250m",
        "retrieved_at": None,
        "verification_status": "map_derived_estimate",
        "is_laboratory_measurement": False,
        "resolution_adequacy_note": sg_resolution_note,
        "availability_status": "not_fetched" if not include_live_raster else "unavailable",
        "uncertainty": "Returns Q0.05 / Q0.50 / Q0.95 prediction quantiles when queried.",
        "parameters": {},
    }

    if include_live_raster:
        provider = SoilGridsProvider()
        target_poly: Polygon
        if validated.geometry_type == "Point":
            lon, lat = validated.centroid_longitude, validated.centroid_latitude
            # Small ~10m bounding query box solely to sample the enclosing 250m WCS pixel
            eps = 0.0001
            target_poly = Polygon(
                [(lon - eps, lat - eps), (lon + eps, lat - eps), (lon + eps, lat + eps), (lon - eps, lat + eps), (lon - eps, lat - eps)]
            )
        elif validated.shapely_geom.geom_type == "MultiPolygon":
            target_poly = max(validated.shapely_geom.geoms, key=lambda g: g.area)
        else:
            target_poly = validated.shapely_geom

        try:
            observations = provider.extract_farm_soil(target_poly, depth="0-5cm")
            raster_observation["retrieved_at"] = datetime.utcnow().isoformat() + "Z"
            has_any_value = any(obs.value is not None for obs in observations.values())
            raster_observation["availability_status"] = "map_derived_available" if has_any_value else "source_unavailable"
            raster_observation["parameters"] = {
                k: {
                    "value": obs.value,
                    "unit": obs.unit,
                    "uncertainty": obs.uncertainty,
                    "verification_status": obs.verification_status.value,
                    "availability_status": obs.availability_status.value,
                    "spatial_resolution": obs.spatial_resolution,
                    "scientific_note": obs.scientific_note,
                }
                for k, obs in observations.items()
            }
        except Exception as exc:
            logger.warning("SoilGrids raster lookup failed cleanly: %s", exc)
            raster_observation["availability_status"] = "source_unavailable"
            raster_observation["error"] = str(exc)

    return {
        "vector_soil_mapping_units": {
            "coverage_status": (
                "missing_verified_dataset"
                if not has_smu_layer
                else ("verified" if smu_intersections else "outside_verified_coverage")
            ),
            "intersections": smu_intersections,
            "note": (
                "Authoritative NBSS&LUP / Maharashtra soil mapping unit vector layer is not loaded."
                if not has_smu_layer
                else None
            ),
        },
        "mapped_raster_soil": raster_observation,
        "laboratory_isolation_guarantee": (
            "Mapped soil estimates and SoilGrids predictions are strictly isolated from laboratory/Soil Health Card measurements and never fabricate available NPK."
        ),
    }


def analyze_farm_spatial_context(
    db: Session,
    validated: ValidatedGeometry,
    *,
    include_live_raster: bool = False,
) -> Dict[str, Any]:
    """Run complete spatial analysis (admin, agro-climatic zones, soil layer coverage) for a validated geometry."""
    admin = resolve_admin_hierarchy(db, validated)
    zones = resolve_agro_climatic_zones(db, validated)
    soil = resolve_soil_layer_coverage(db, validated, include_live_raster=include_live_raster)
    return {
        "geometry_type": validated.geometry_type,
        "srid": validated.srid,
        "centroid": {
            "longitude": validated.centroid_longitude,
            "latitude": validated.centroid_latitude,
        },
        "representative_point": {
            "longitude": validated.representative_longitude,
            "latitude": validated.representative_latitude,
        },
        "within_maharashtra_bounds": validated.within_maharashtra_bounds,
        "administrative_lookup": admin,
        "agro_climatic_zones": zones,
        "soil_coverage": soil,
        "provenance": {
            "spatial_query_engine": _engine_label(db),
            "is_authoritative_postgis": _is_postgres(db),
            "loaded_datasets": [
                {
                    "dataset_key": d.dataset_key,
                    "layer_type": d.layer_type,
                    "dataset_version": d.dataset_version,
                    "source_organization": d.source_organization,
                    "licence_name": d.licence_name,
                    "feature_count": d.feature_count,
                }
                for d in db.query(SpatialDatasetRegistryModel).all()
            ],
        },
    }


def search_verified_admin_boundaries(
    db: Session,
    *,
    query: str,
    admin_level: Optional[str] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    """Search verified Maharashtra administrative boundaries only (never fabricated lists)."""
    q = db.query(AdministrativeBoundaryModel).filter(AdministrativeBoundaryModel.is_verified.is_(True))
    has_any = q.first() is not None
    if not has_any:
        return {
            "has_verified_coverage": False,
            "results": [],
            "message": "No verified Maharashtra administrative boundary dataset is currently loaded.",
        }

    if admin_level:
        q = q.filter(AdministrativeBoundaryModel.admin_level == admin_level.lower())

    term = f"%{query.strip()}%"
    if query.strip():
        q = q.filter(
            AdministrativeBoundaryModel.village_name.ilike(term)
            | AdministrativeBoundaryModel.taluka_name.ilike(term)
            | AdministrativeBoundaryModel.district_name.ilike(term)
        )

    rows = q.limit(min(max(limit, 1), 50)).all()
    results = []
    for r in rows:
        geom = _row_to_shapely(r)
        rep = geom.representative_point()
        results.append(
            {
                "id": r.id,
                "admin_level": r.admin_level,
                "state": r.state_name,
                "district": r.district_name,
                "taluka": r.taluka_name,
                "village": r.village_name,
                "lgd_code": r.lgd_code,
                "centroid": {"longitude": round(float(rep.x), 6), "latitude": round(float(rep.y), 6)},
                "source_provenance": r.source_provenance,
                "dataset_version": r.dataset_version,
                "licence": r.licence,
            }
        )
    return {
        "has_verified_coverage": True,
        "results": results,
        "message": None,
    }
