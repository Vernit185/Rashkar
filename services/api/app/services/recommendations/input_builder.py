"""Build TypedAnalysisInput from FarmModel, Phase 1 spatial analysis, confirmed lab tests, and SoilGrids/climate observations."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from cropnet.services.api.app.models.soil_and_farm import (
    FarmModel,
    FarmSoilProfileModel,
)
from cropnet.services.api.app.models.soil_reports import (
    SoilMeasurementModel,
    SoilTestReportModel,
)
from cropnet.services.api.app.models.water import (
    WaterMeasurementModel,
    WaterSourceModel,
    WaterTestReportModel,
)
from cropnet.services.api.app.models.weather import FarmClimateSummaryModel
from cropnet.services.api.app.schemas.recommendations import (
    AdministrativeContextInput,
    ClimateContextInput,
    CroppingHistoryInput,
    FarmerSoilObservations,
    IrrigationWaterContextInput,
    LaboratorySoilObservations,
    MappedSoilObservations,
    ObservationOrigin,
    SoilMappingUnitInput,
    SoilObservationBundle,
    TypedAnalysisInput,
    ZoneIntersectionInput,
)
from cropnet.services.api.app.services.geospatial.geometry import validate_geojson_geometry
from cropnet.services.api.app.services.geospatial.spatial_lookup import (
    analyze_farm_spatial_context,
)
from cropnet.services.api.app.services.water_intelligence.evaluator import (
    normalize_water_measurement,
)

logger = logging.getLogger(__name__)


def _apply_farmer_overrides(
    base: TypedAnalysisInput,
    farmer_inputs: Optional[Dict[str, Any]],
) -> TypedAnalysisInput:
    """Apply progressive farmer-supplied overrides without ever mutating laboratory records."""
    if not farmer_inputs:
        return base

    data = base.model_dump()
    if "manual_season_selection" in farmer_inputs and farmer_inputs["manual_season_selection"]:
        data["manual_season_code"] = str(farmer_inputs["manual_season_selection"]).strip()
    if "manual_season_code" in farmer_inputs and farmer_inputs["manual_season_code"]:
        data["manual_season_code"] = str(farmer_inputs["manual_season_code"]).strip()

    if "farm_area_hectares" in farmer_inputs and farmer_inputs["farm_area_hectares"] is not None:
        data["declared_area_hectares"] = float(farmer_inputs["farm_area_hectares"])
        if not data.get("calculated_area_hectares"):
            data["area_provenance"] = "farmer_declared"

    if "previous_crop" in farmer_inputs and farmer_inputs["previous_crop"] is not None:
        data["cropping_history"]["previous_crop"] = str(farmer_inputs["previous_crop"]).strip()
        data["cropping_history"]["origin"] = ObservationOrigin.FARMER_REPORTED.value
    if "target_bahar" in farmer_inputs and farmer_inputs["target_bahar"]:
        data["cropping_history"]["target_bahar"] = str(farmer_inputs["target_bahar"]).strip()
    if "orchard_age_years" in farmer_inputs and farmer_inputs["orchard_age_years"] is not None:
        data["cropping_history"]["orchard_age_years"] = int(farmer_inputs["orchard_age_years"])

    ir = data["irrigation_water"]
    if "irrigation_available" in farmer_inputs and farmer_inputs["irrigation_available"] is not None:
        val = farmer_inputs["irrigation_available"]
        if isinstance(val, str):
            val = val.strip().lower() in ("yes", "true", "y", "1", "available")
        ir["irrigation_available"] = bool(val)
        ir["availability_origin"] = ObservationOrigin.FARMER_REPORTED.value
    if "irrigation_source_type" in farmer_inputs and farmer_inputs["irrigation_source_type"]:
        ir["irrigation_source_type"] = str(farmer_inputs["irrigation_source_type"]).strip()
        ir["availability_origin"] = ObservationOrigin.FARMER_REPORTED.value
    if "irrigation_reliability" in farmer_inputs and farmer_inputs["irrigation_reliability"]:
        ir["reliability"] = str(farmer_inputs["irrigation_reliability"]).strip()
        ir["availability_origin"] = ObservationOrigin.FARMER_REPORTED.value
    if "seasonal_availability" in farmer_inputs and farmer_inputs["seasonal_availability"]:
        ir["seasonal_availability"] = str(farmer_inputs["seasonal_availability"]).strip()
        ir["availability_origin"] = ObservationOrigin.FARMER_REPORTED.value
    if "alternative_summer_irrigation" in farmer_inputs and farmer_inputs["alternative_summer_irrigation"]:
        ir["alternative_summer_irrigation"] = str(farmer_inputs["alternative_summer_irrigation"]).strip()

    soil_bundle = data.get("soil_observations") or {}
    farmer_soil = soil_bundle.get("farmer_reported") or {"origin": ObservationOrigin.FARMER_REPORTED.value}
    touched_soil = False
    if "soil_texture" in farmer_inputs and farmer_inputs["soil_texture"]:
        farmer_soil["soil_texture"] = str(farmer_inputs["soil_texture"]).strip()
        touched_soil = True
    if "soil_depth_cm" in farmer_inputs and farmer_inputs["soil_depth_cm"] is not None:
        farmer_soil["soil_depth_cm"] = float(farmer_inputs["soil_depth_cm"])
        touched_soil = True
    if "soil_drainage" in farmer_inputs and farmer_inputs["soil_drainage"]:
        farmer_soil["drainage"] = str(farmer_inputs["soil_drainage"]).strip()
        touched_soil = True
    if "drainage" in farmer_inputs and farmer_inputs["drainage"]:
        farmer_soil["drainage"] = str(farmer_inputs["drainage"]).strip()
        touched_soil = True
    if "water_table_depth_m" in farmer_inputs and farmer_inputs["water_table_depth_m"] is not None:
        farmer_soil["water_table_depth_m"] = float(farmer_inputs["water_table_depth_m"])
        touched_soil = True
    if touched_soil:
        soil_bundle["farmer_reported"] = farmer_soil
        data["soil_observations"] = soil_bundle

    return TypedAnalysisInput(**data)


def build_typed_analysis_input(
    db: Session,
    *,
    farm_id: Optional[str] = None,
    owner_id: Optional[str] = None,
    analysis_date: Optional[date] = None,
    manual_season_code: Optional[str] = None,
    target_crops: Optional[List[str]] = None,
    parent_run_id: Optional[str] = None,
    farmer_inputs: Optional[Dict[str, Any]] = None,
    override: Optional[TypedAnalysisInput] = None,
    include_live_soil_raster: bool = False,
) -> TypedAnalysisInput:
    """Assemble TypedAnalysisInput preserving lab, mapped, and farmer-reported provenance."""
    eff_date = analysis_date or date.today()

    if override is not None:
        base = override.model_copy(
            update={
                "farm_id": override.farm_id or farm_id,
                "owner_id": override.owner_id or owner_id,
                "analysis_date": analysis_date or override.analysis_date,
                "manual_season_code": manual_season_code or override.manual_season_code,
                "target_crops": target_crops if target_crops is not None else override.target_crops,
                "parent_run_id": parent_run_id or override.parent_run_id,
            }
        )
        return _apply_farmer_overrides(base, farmer_inputs)

    if not farm_id:
        base = TypedAnalysisInput(
            owner_id=owner_id,
            analysis_date=eff_date,
            manual_season_code=manual_season_code,
            target_crops=target_crops,
            parent_run_id=parent_run_id,
            administrative_context=AdministrativeContextInput(
                state=None,
                coverage_status="missing_spatial_input",
                missing_spatial_dimensions=[
                    "farm_geometry",
                    "agro_climatic_zone",
                    "district",
                    "taluka",
                    "soil_mapping_unit",
                ],
            ),
        )
        return _apply_farmer_overrides(base, farmer_inputs)

    farm = db.query(FarmModel).filter(FarmModel.id == farm_id).first()
    if not farm:
        raise ValueError(f"Farm '{farm_id}' not found.")

    # 1. Phase 1 Spatial Analysis (never centroid-only, never inferred coordinates)
    missing_spatial: List[str] = []
    zone_intersections: List[ZoneIntersectionInput] = []
    smu_list: List[SoilMappingUnitInput] = []
    admin_ctx = AdministrativeContextInput(
        state=farm.state,
        district=farm.district,
        taluka=farm.taluka,
        village=farm.village,
        coverage_status="unverified",
        is_spatial_verified=False,
    )
    mapped_soil: Optional[MappedSoilObservations] = None

    try:
        validated = validate_geojson_geometry(farm.geometry_geojson)
        spatial = analyze_farm_spatial_context(
            db,
            validated,
            include_live_raster=include_live_soil_raster,
        )
        admin_lookup = spatial.get("administrative_lookup") or {}
        resolved_h = admin_lookup.get("resolved_hierarchy") or {}
        admin_status = admin_lookup.get("coverage_status", "missing_verified_dataset")
        level_statuses = admin_lookup.get("level_statuses") or {}
        for lvl in ("district", "taluka", "village"):
            if level_statuses.get(lvl) in ("missing_verified_dataset", "outside_verified_coverage") and not resolved_h.get(lvl):
                missing_spatial.append(lvl)

        admin_ctx = AdministrativeContextInput(
            state=resolved_h.get("state") or farm.state,
            district=resolved_h.get("district") or farm.district,
            taluka=resolved_h.get("taluka") or farm.taluka,
            village=resolved_h.get("village") or farm.village,
            coverage_status=admin_status,
            boundary_ambiguous=bool(admin_lookup.get("boundary_ambiguous")),
            is_spatial_verified=admin_status in ("verified_exact", "verified_partial"),
            missing_spatial_dimensions=[],
        )

        zones_block = spatial.get("agro_climatic_zones") or {}
        if zones_block.get("coverage_status") in ("missing_verified_dataset", "outside_verified_coverage"):
            missing_spatial.append("agro_climatic_zone")
        for zi in zones_block.get("intersections", []):
            zone_intersections.append(
                ZoneIntersectionInput(
                    zone_code=zi["zone_code"],
                    zone_name=zi.get("zone_name"),
                    zone_label=zi.get("zone_label"),
                    area_hectares=float(zi.get("area_hectares") or 0.0),
                    area_acres=float(zi.get("area_acres") or 0.0),
                    percentage_of_farm_mapped_area=zi.get("percentage_of_farm_mapped_area"),
                    containment_status=zi.get("containment_status", "point_covered"),
                    source_provenance=zi.get("source_provenance"),
                    dataset_version=zi.get("dataset_version"),
                    licence=zi.get("licence"),
                )
            )

        soil_cov = spatial.get("soil_coverage") or {}
        smu_block = soil_cov.get("vector_soil_mapping_units") or {}
        if smu_block.get("coverage_status") in ("missing_verified_dataset", "outside_verified_coverage"):
            missing_spatial.append("soil_mapping_unit")
        for smu in smu_block.get("intersections", []):
            smu_list.append(
                SoilMappingUnitInput(
                    unit_code=smu["unit_code"],
                    unit_name=smu.get("unit_name"),
                    soil_series=smu.get("soil_series"),
                    texture_class=smu.get("texture_class"),
                    depth_class=smu.get("depth_class"),
                    drainage_class=smu.get("drainage_class"),
                    spatial_scale=smu.get("spatial_scale"),
                    area_hectares=float(smu.get("area_hectares") or 0.0),
                    percentage_of_farm_mapped_area=smu.get("percentage_of_farm_mapped_area"),
                    source_provenance=smu.get("source_provenance"),
                    dataset_version=smu.get("dataset_version"),
                )
            )

        raster = soil_cov.get("mapped_raster_soil") or {}
        if raster.get("availability_status") == "map_derived_available":
            params = raster.get("parameters") or {}
            mapped_soil = MappedSoilObservations(
                source=raster.get("provider") or "ISRIC SoilGrids 2.0",
                spatial_resolution=raster.get("spatial_resolution") or "250m",
                retrieved_at=raster.get("retrieved_at"),
                uncertainty_note=raster.get("resolution_adequacy_note"),
                soil_ph=params.get("phh2o", {}).get("value"),
                clay_pct=params.get("clay", {}).get("value"),
                sand_pct=params.get("sand", {}).get("value"),
                silt_pct=params.get("silt", {}).get("value"),
                soc_pct=(
                    round(float(params["soc"]["value"]) / 10.0, 2)
                    if params.get("soc", {}).get("value") is not None
                    else None
                ),
            )
    except Exception as exc:
        logger.warning("Spatial analysis failed for farm %s during recommendation input build: %s", farm_id, exc)
        missing_spatial.extend(["agro_climatic_zone", "soil_mapping_unit"])

    # Also check stored FarmSoilProfileModel (ISRIC SoilGrids 250m cache) if mapped_soil not fetched live
    if mapped_soil is None:
        latest_profile = (
            db.query(FarmSoilProfileModel)
            .filter(FarmSoilProfileModel.farm_id == farm_id)
            .order_by(FarmSoilProfileModel.created_at.desc())
            .first()
        )
        if latest_profile and latest_profile.parameters:
            by_key = {p.parameter_key: p for p in latest_profile.parameters if p.value is not None}
            if by_key:
                mapped_soil = MappedSoilObservations(
                    source="ISRIC SoilGrids 2.0",
                    spatial_resolution=next(iter(by_key.values())).spatial_resolution or "250m",
                    depth_interval=next(iter(by_key.values())).depth_interval or "0-5cm",
                    retrieved_at=latest_profile.created_at.isoformat() + "Z" if latest_profile.created_at else None,
                    uncertainty_note=latest_profile.disclaimer,
                    soil_ph=by_key["phh2o"].value if "phh2o" in by_key else (by_key["soil_ph"].value if "soil_ph" in by_key else None),
                    clay_pct=by_key["clay"].value if "clay" in by_key else None,
                    sand_pct=by_key["sand"].value if "sand" in by_key else None,
                    silt_pct=by_key["silt"].value if "silt" in by_key else None,
                    soc_pct=(
                        round(float(by_key["soc"].value) / 10.0, 2)
                        if "soc" in by_key and by_key["soc"].unit in ("g/kg", "g kg-1")
                        else (by_key["soc"].value if "soc" in by_key else None)
                    ),
                    texture_class=smu_list[0].texture_class if smu_list else None,
                    depth_class=smu_list[0].depth_class if smu_list else None,
                    drainage_class=smu_list[0].drainage_class if smu_list else None,
                )

    if mapped_soil is None and smu_list:
        mapped_soil = MappedSoilObservations(
            source=smu_list[0].source_provenance or "Soil Mapping Unit",
            spatial_resolution=smu_list[0].spatial_scale or "1:50000",
            texture_class=smu_list[0].texture_class,
            depth_class=smu_list[0].depth_class,
            drainage_class=smu_list[0].drainage_class,
        )

    admin_ctx.missing_spatial_dimensions = sorted(set(missing_spatial))

    # 2. Confirmed Laboratory / Soil Health Card measurements (never fabricated)
    lab_soil: Optional[LaboratorySoilObservations] = None
    confirmed_soil_rows = (
        db.query(SoilMeasurementModel)
        .join(SoilTestReportModel, SoilMeasurementModel.report_id == SoilTestReportModel.id)
        .filter(
            SoilMeasurementModel.farm_id == farm_id,
            SoilTestReportModel.review_status == "CONFIRMED",
            SoilMeasurementModel.verification_status.in_(["FARMER_CONFIRMED", "FARMER_CORRECTED"]),
        )
        .order_by(SoilTestReportModel.report_date.desc(), SoilMeasurementModel.created_at.desc())
        .all()
    )
    if confirmed_soil_rows:
        latest_soil: Dict[str, SoilMeasurementModel] = {}
        for m in confirmed_soil_rows:
            if m.parameter_key not in latest_soil:
                latest_soil[m.parameter_key] = m

        def _sval(key: str) -> Optional[float]:
            m = latest_soil.get(key)
            if not m:
                return None
            return m.farmer_corrected_value if m.farmer_corrected_value is not None else (
                m.normalized_value if m.normalized_value is not None else m.original_value
            )

        rep = confirmed_soil_rows[0].report
        lab_soil = LaboratorySoilObservations(
            soil_ph=_sval("soil_ph") or _sval("ph"),
            organic_carbon_pct=_sval("organic_carbon") or _sval("soc"),
            electrical_conductivity_ds_m=_sval("electrical_conductivity") or _sval("ec"),
            soil_texture=latest_soil["soil_texture"].original_value_text if "soil_texture" in latest_soil else None,
            soil_depth_cm=_sval("soil_depth_cm"),
            drainage=latest_soil["drainage"].original_value_text if "drainage" in latest_soil else None,
            available_nitrogen_kg_ha=_sval("available_nitrogen"),
            available_phosphorus_kg_ha=_sval("available_phosphorus"),
            available_potassium_kg_ha=_sval("available_potassium"),
            laboratory_name=rep.laboratory_name if rep else None,
            measurement_date=rep.report_date.date().isoformat() if (rep and rep.report_date) else None,
            report_id=rep.id if rep else None,
        )

    # 3. Climate summary (strictly non-synthetic)
    climate_ctx = ClimateContextInput()
    climate_row = (
        db.query(FarmClimateSummaryModel)
        .filter(FarmClimateSummaryModel.farm_id == farm_id)
        .order_by(FarmClimateSummaryModel.created_at.desc())
        .first()
    )
    if climate_row:
        climate_ctx = ClimateContextInput(
            origin=ObservationOrigin.MAPPED_OBSERVATION,
            is_available=True,
            source=climate_row.source,
            period_description=climate_row.period_description,
            observed_at=climate_row.created_at.isoformat() + "Z" if climate_row.created_at else None,
            annual_rainfall_mm=climate_row.annual_rainfall_mm,
            monsoon_rainfall_mm=climate_row.monsoon_rainfall_mm,
            mean_temperature_c=climate_row.mean_temperature_c,
            min_temperature_c=climate_row.min_temperature_c,
            max_temperature_c=climate_row.max_temperature_c,
        )

    # 4. Irrigation availability & Water lab chemistry (unit-safe, strictly separated)
    water_source = (
        db.query(WaterSourceModel)
        .filter(WaterSourceModel.farm_id == farm_id, WaterSourceModel.is_active.is_(True))
        .order_by(WaterSourceModel.updated_at.desc())
        .first()
    )
    ir_available: Optional[bool] = None
    ir_src_type = water_source.source_type if water_source else (farm.water_source if farm.water_source != "unknown" else None)
    if water_source is not None:
        ir_available = water_source.source_type != "rainfed"
    elif farm.irrigation_type and farm.irrigation_type not in ("unknown", ""):
        ir_available = farm.irrigation_type.lower() not in ("rainfed", "none", "dryland")

    ir_ctx = IrrigationWaterContextInput(
        availability_origin=(
            ObservationOrigin.FARMER_REPORTED if (water_source or ir_src_type or ir_available is not None) else ObservationOrigin.UNKNOWN
        ),
        irrigation_available=ir_available,
        irrigation_source_type=ir_src_type,
        seasonal_availability=water_source.seasonal_availability if water_source else None,
        reliability=water_source.reliability if water_source else None,
        irrigation_method=water_source.irrigation_method if water_source else (farm.irrigation_type if farm.irrigation_type != "unknown" else None),
        daily_available_hours=water_source.daily_available_hours if water_source else None,
        water_source_name=water_source.name if water_source else None,
    )

    confirmed_water_rows = (
        db.query(WaterMeasurementModel)
        .join(WaterTestReportModel, WaterMeasurementModel.report_id == WaterTestReportModel.id)
        .filter(
            WaterMeasurementModel.farm_id == farm_id,
            WaterTestReportModel.review_status == "CONFIRMED",
            WaterMeasurementModel.verification_status.in_(["FARMER_CONFIRMED", "FARMER_CORRECTED"]),
        )
        .order_by(WaterTestReportModel.confirmed_at.desc(), WaterMeasurementModel.created_at.desc())
        .all()
    )
    if confirmed_water_rows:
        latest_w: Dict[str, WaterMeasurementModel] = {}
        for wm in confirmed_water_rows:
            if wm.parameter_key not in latest_w:
                latest_w[wm.parameter_key] = wm

        def _wnorm(key: str) -> Optional[float]:
            wm = latest_w.get(key)
            if not wm:
                return None
            raw_v = wm.farmer_corrected_value if wm.farmer_corrected_value is not None else wm.original_value
            norm_v, _ = normalize_water_measurement(key, raw_v, wm.original_unit or "")
            return norm_v

        wrep = confirmed_water_rows[0].report
        ir_ctx.quality_origin = ObservationOrigin.LABORATORY_MEASURED
        ir_ctx.is_water_lab_tested = True
        ir_ctx.water_measurement_date = (
            wrep.report_date.date().isoformat()
            if (wrep and wrep.report_date)
            else (wrep.confirmed_at.date().isoformat() if (wrep and wrep.confirmed_at) else None)
        )
        ir_ctx.water_ec_ds_m = _wnorm("electrical_conductivity")
        ir_ctx.water_sar = _wnorm("sar")
        ir_ctx.water_rsc_meq_l = _wnorm("rsc")
        ir_ctx.water_ph = _wnorm("ph")
        ir_ctx.water_boron_mg_l = _wnorm("boron")
        ir_ctx.water_nitrate_mg_l = _wnorm("nitrate")
        ir_ctx.water_chloride_meq_l = _wnorm("chloride")
        ir_ctx.water_tds_mg_l = _wnorm("tds")

    base = TypedAnalysisInput(
        farm_id=farm.id,
        owner_id=owner_id or farm.owner_id,
        analysis_date=eff_date,
        geometry=farm.geometry_geojson,
        geometry_type=farm.geometry_type,
        latitude=farm.centroid_latitude,
        longitude=farm.centroid_longitude,
        declared_area_hectares=farm.declared_area_hectares,
        calculated_area_hectares=farm.calculated_area_hectares,
        area_provenance=farm.area_provenance,
        administrative_context=admin_ctx,
        agro_climatic_zone_intersections=zone_intersections,
        soil_mapping_units=smu_list,
        soil_observations=SoilObservationBundle(
            laboratory=lab_soil,
            mapped=mapped_soil,
        ),
        climate_context=climate_ctx,
        irrigation_water=ir_ctx,
        manual_season_code=manual_season_code,
        cropping_history=CroppingHistoryInput(),
        target_crops=target_crops,
        parent_run_id=parent_run_id,
    )
    return _apply_farmer_overrides(base, farmer_inputs)
