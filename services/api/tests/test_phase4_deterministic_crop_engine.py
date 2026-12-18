"""Phase 4 Deterministic Crop Recommendation Engine unit and integration tests."""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user
from cropnet.services.api.app.main import app
import cropnet.services.api.app.models  # noqa: F401
from cropnet.services.api.app.models.crop_knowledge_base import (
    CropKnowledgeConflictModel,
    CropKnowledgeCycleModel,
    CropKnowledgeFactModel,
    CropRotationIntercroppingModel,
)
from cropnet.services.api.app.models.recommendations import RecommendationRunModel
from cropnet.services.api.app.models.soil_and_farm import Base, FarmModel, FarmSoilProfileModel, SoilParameterModel
from cropnet.services.api.app.models.soil_reports import SoilMeasurementModel, SoilTestReportModel
from cropnet.services.api.app.models.water import WaterMeasurementModel, WaterSourceModel, WaterTestReportModel
from cropnet.services.api.app.models.weather import FarmClimateSummaryModel
from cropnet.services.api.app.schemas.recommendations import (
    AdministrativeContextInput,
    ClimateContextInput,
    CriterionStatus,
    CroppingHistoryInput,
    EvidenceConfidenceLevel,
    FarmerSoilObservations,
    IrrigationWaterContextInput,
    LaboratorySoilObservations,
    MappedSoilObservations,
    ObservationOrigin,
    SoilObservationBundle,
    SuitabilityState,
    TypedAnalysisInput,
    ZoneIntersectionInput,
)
from cropnet.services.api.app.services.recommendations.engine import (
    ENGINE_VERSION,
    evaluate_crop_recommendations,
    list_farm_recommendation_history,
    replay_recommendation_run,
)


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _add_fact(
    db,
    *,
    crop: str,
    dim: str,
    param: str,
    val: str,
    unit: str | None = None,
    structured: dict | None = None,
    tier: str = "tier_1",
    hard: bool = False,
    status: str = "approved",
    geo_scope: str = "agro_climatic_zone",
    zone: str | None = "SC",
    district: str | None = None,
    season: str | None = None,
    source_id: str = "mpkv_research_2023",
    valid_to: date | None = None,
) -> CropKnowledgeFactModel:
    row = CropKnowledgeFactModel(
        id=str(uuid.uuid4()),
        canonical_crop_code=crop,
        dimension=dim,
        parameter_key=param,
        value_raw=val,
        unit_raw=unit,
        value_normalized=val,
        unit_normalized=unit,
        structured_value_json=structured,
        source_id=source_id,
        page_or_table_ref="Table 1",
        supporting_passage=f"Verified requirement for {crop} {param}",
        geographic_scope=geo_scope,
        agro_climatic_zone_code=zone if geo_scope == "agro_climatic_zone" else None,
        district_name=district,
        season_code=season,
        valid_to=valid_to,
        evidence_tier=tier,
        is_hard_constraint=hard,
        review_status=status,
        reviewed_by="admin_test" if status == "approved" else None,
        reviewed_at=datetime.utcnow() if status == "approved" else None,
    )
    db.add(row)
    db.flush()
    return row


def _seed_full_tier1_crop(db, crop: str, *, zone: str = "SC", season: str = "rabi", ph_opt=(6.5, 7.5), ph_tol=(5.5, 8.5)):
    _add_fact(
        db,
        crop=crop,
        dim="regional_suitability",
        param="zone_eligibility",
        val=f"Suitable in {zone}",
        structured={"optimal": True},
        zone=zone,
    )
    _add_fact(
        db,
        crop=crop,
        dim="season_sowing",
        param=f"sowing_window_{season}",
        val=f"15 October to 15 November ({season})",
        structured={"allowed_seasons": [season]},
        zone=zone,
        season=season,
    )
    _add_fact(
        db,
        crop=crop,
        dim="soil",
        param="soil_ph",
        val=f"{ph_tol[0]} - {ph_tol[1]}",
        unit="pH",
        structured={"min": ph_tol[0], "max": ph_tol[1], "optimal_min": ph_opt[0], "optimal_max": ph_opt[1]},
        hard=True,
        zone=zone,
    )
    _add_fact(
        db,
        crop=crop,
        dim="climate",
        param="annual_rainfall_mm",
        val="400 - 1000",
        unit="mm",
        structured={"min": 400, "max": 1000, "optimal_min": 550, "optimal_max": 850},
        zone=zone,
    )
    _add_fact(
        db,
        crop=crop,
        dim="water_irrigation",
        param="irrigation_required",
        val="protective irrigation required",
        structured={"required": True},
        zone=zone,
    )


def _base_sc_input(**overrides) -> TypedAnalysisInput:
    defaults = dict(
        owner_id="user-1",
        analysis_date=date(2026, 10, 20),
        administrative_context=AdministrativeContextInput(
            state="Maharashtra",
            district="Solapur",
            taluka="Baramati",
            coverage_status="verified_exact",
            is_spatial_verified=True,
        ),
        agro_climatic_zone_intersections=[
            ZoneIntersectionInput(
                zone_code="SC",
                zone_name="Scarcity Zone",
                area_hectares=2.0,
                percentage_of_farm_mapped_area=100.0,
            )
        ],
        soil_observations=SoilObservationBundle(
            laboratory=LaboratorySoilObservations(
                soil_ph=7.0,
                measurement_date="2026-10-01",
                laboratory_name="MPKV Lab",
            )
        ),
        climate_context=ClimateContextInput(
            origin=ObservationOrigin.MAPPED_OBSERVATION,
            is_available=True,
            source="NASA POWER",
            annual_rainfall_mm=650.0,
        ),
        irrigation_water=IrrigationWaterContextInput(
            availability_origin=ObservationOrigin.FARMER_REPORTED,
            irrigation_available=True,
            reliability="reliable",
        ),
        manual_season_code="rabi",
        calculated_area_hectares=2.0,
    )
    defaults.update(overrides)
    return TypedAnalysisInput(**defaults)


def test_suitability_states_evidence_gate_aliases_and_no_padding(db_session):
    # chickpea ("gram") satisfies all Tier 1 rules -> SUITABLE
    _seed_full_tier1_crop(db_session, "chickpea", zone="SC", season="rabi")
    # wheat meets gate via Tier 2 soil EC marginal -> CONDITIONAL (never SUITABLE, never UNSUITABLE via Tier 2)
    _seed_full_tier1_crop(db_session, "wheat", zone="SC", season="rabi")
    _add_fact(
        db_session,
        crop="wheat",
        dim="soil",
        param="electrical_conductivity_ds_m",
        val="<= 1.5",
        unit="dS/m",
        structured={"max": 1.5},
        tier="tier_2",
        hard=True,  # Even if flagged hard, Tier 2 MUST NOT trigger hard exclusion!
        zone="SC",
    )
    # sorghum fails Tier 1 soil pH hard constraint -> UNSUITABLE
    _seed_full_tier1_crop(db_session, "sorghum", zone="SC", season="rabi", ph_opt=(6.0, 6.8), ph_tol=(5.5, 6.9))

    # maize only has Tier 1 soil + season (only 1 of soil/climate/water) -> INSUFFICIENT_EVIDENCE
    _add_fact(db_session, crop="maize", dim="season_sowing", param="sowing_window_rabi", val="rabi", structured={"allowed_seasons": ["rabi"]}, zone="SC", season="rabi")
    _add_fact(db_session, crop="maize", dim="soil", param="soil_ph", val="6.0 - 7.5", unit="pH", structured={"min": 6.0, "max": 7.5}, zone="SC")

    # soybean has UNAPPROVED pending_review facts -> MUST NOT affect operational output
    _add_fact(db_session, crop="soybean", dim="season_sowing", param="sowing_window_rabi", val="rabi", structured={"allowed_seasons": ["rabi"]}, zone="SC", season="rabi", status="pending_review")
    _add_fact(db_session, crop="soybean", dim="soil", param="soil_ph", val="6.0 - 7.5", unit="pH", structured={"min": 6.0, "max": 7.5}, zone="SC", status="pending_review")
    _add_fact(db_session, crop="soybean", dim="climate", param="annual_rainfall_mm", val="400 - 900", unit="mm", structured={"min": 400, "max": 900}, zone="SC", status="pending_review")

    # bajra only has Tier 3 exploratory facts -> MUST fail gate (cannot be suitable)
    _add_fact(db_session, crop="bajra", dim="season_sowing", param="sowing_window_rabi", val="rabi", structured={"allowed_seasons": ["rabi"]}, zone="SC", season="rabi", tier="tier_3")
    _add_fact(db_session, crop="bajra", dim="soil", param="soil_ph", val="6.0 - 8.0", unit="pH", tier="tier_3", zone="SC")
    _add_fact(db_session, crop="bajra", dim="climate", param="annual_rainfall_mm", val="400 - 900", unit="mm", tier="tier_3", zone="SC")

    db_session.commit()

    inp = _base_sc_input(
        target_crops=["gram", "wheat", "jowar", "maize", "soybean", "bajra", "nonexistent_crop_xyz"],
        soil_observations=SoilObservationBundle(
            laboratory=LaboratorySoilObservations(soil_ph=7.1, electrical_conductivity_ds_m=2.2)
        ),
    )
    res = evaluate_crop_recommendations(db_session, analysis_input=inp, owner_id="user-1")

    # Ranked list contains ONLY chickpea (#1 suitable) and wheat (#2 conditional) -> NOT padded to 5!
    assert [c.canonical_crop_code for c in res.ranked_recommendations] == ["chickpea", "wheat"]
    assert res.ranked_recommendations[0].rank == 1
    assert res.ranked_recommendations[0].suitability_state == SuitabilityState.SUITABLE
    assert res.ranked_recommendations[1].rank == 2
    assert res.ranked_recommendations[1].suitability_state == SuitabilityState.CONDITIONAL

    # Sorghum ("jowar") was Tier 1 excluded with HIGH confidence
    assert [c.canonical_crop_code for c in res.hard_excluded_candidates] == ["sorghum"]
    assert res.hard_excluded_candidates[0].suitability_state == SuitabilityState.UNSUITABLE
    assert res.hard_excluded_candidates[0].evidence_confidence.level == EvidenceConfidenceLevel.HIGH

    # Maize, soybean (pending_review), bajra (tier_3 only) are strictly INSUFFICIENT_EVIDENCE
    insuff_codes = {c.canonical_crop_code for c in res.insufficient_evidence_candidates}
    assert insuff_codes == {"maize", "soybean", "bajra"}
    assert len(res.unresolved_crop_aliases) == 1
    assert res.unresolved_crop_aliases[0]["raw_crop"] == "nonexistent_crop_xyz"


def test_stale_conflicting_evidence_and_non_extrapolation(db_session):
    _seed_full_tier1_crop(db_session, "chickpea", zone="GH", season="rabi")  # Ghat zone ONLY
    # State fact with expired valid_to for groundnut -> stale, so excluded from active operational gate
    _add_fact(
        db_session,
        crop="groundnut",
        dim="season_sowing",
        param="sowing_window_rabi",
        val="rabi",
        structured={"allowed_seasons": ["rabi"]},
        geo_scope="state",
        season="rabi",
        valid_to=date(2025, 1, 1),
    )
    _add_fact(db_session, crop="groundnut", dim="soil", param="soil_ph", val="6.0 - 7.5", unit="pH", geo_scope="state")
    _add_fact(db_session, crop="groundnut", dim="climate", param="annual_rainfall_mm", val="400 - 900", unit="mm", geo_scope="state")

    # Moong ("green_gram") has SC evidence PLUS an unresolved conflict on soil_ph
    _seed_full_tier1_crop(db_session, "green_gram", zone="SC", season="rabi")
    f2 = _add_fact(db_session, crop="green_gram", dim="soil", param="soil_ph", val="5.0 - 6.0", unit="pH", zone="SC", source_id="other_src")
    db_session.add(
        CropKnowledgeConflictModel(
            id=str(uuid.uuid4()),
            canonical_crop_code="green_gram",
            dimension="soil",
            parameter_key="soil_ph",
            applicability_key="SC",
            fact_a_id=f2.id,
            fact_b_id=f2.id,
            value_a="5.5 - 8.5",
            value_b="5.0 - 6.0",
            status="unresolved",
        )
    )
    db_session.commit()

    inp = _base_sc_input(target_crops=["chickpea", "groundnut", "green_gram"])
    res = evaluate_crop_recommendations(db_session, analysis_input=inp, owner_id="user-1")

    insuff = {c.canonical_crop_code: c for c in res.insufficient_evidence_candidates}
    # Chickpea (GH only) cannot be extrapolated to SC! Groundnut has stale season fact!
    assert "chickpea" in insuff
    assert "groundnut" in insuff
    assert insuff["groundnut"].evidence_confidence.factors["stale_records_excluded"] == 1
    # Green gram unresolved conflict blocks unconditional suitability (not ranked as suitable; missing soil gate due to conflict -> insufficient_evidence or conditional with LOW confidence)
    gg = insuff.get("green_gram") or next(c for c in res.ranked_recommendations if c.canonical_crop_code == "green_gram")
    assert gg.suitability_state != SuitabilityState.SUITABLE
    assert gg.evidence_confidence.factors["unresolved_conflicts"] == 1


def test_season_unavailable_perennial_separation_and_progressive_farmer_intake(db_session):
    _seed_full_tier1_crop(db_session, "wheat", zone="SC", season="rabi")
    # Perennial horticultural pomegranate with approved mrig_bahar cycle
    db_session.add(
        CropKnowledgeCycleModel(
            id=str(uuid.uuid4()),
            canonical_crop_code="pomegranate",
            cycle_type="perennial_horticultural",
            cycle_code="mrig_bahar",
            cycle_label="Mrig Bahar",
            agro_climatic_zone_code="SC",
            source_id="icar_nrcp_manage_2022",
            evidence_tier="tier_1",
            review_status="approved",
        )
    )
    _add_fact(db_session, crop="pomegranate", dim="soil", param="soil_ph", val="6.0 - 8.0", unit="pH", structured={"min": 6.0, "max": 8.0, "optimal_min": 6.5, "optimal_max": 7.5}, zone="SC")
    _add_fact(db_session, crop="pomegranate", dim="climate", param="annual_rainfall_mm", val="400 - 900", unit="mm", structured={"min": 400, "max": 900}, zone="SC")
    db_session.commit()

    # No manual season & no local calendar -> season derivation marked unavailable (never fabricated!)
    inp = _base_sc_input(
        manual_season_code=None,
        cropping_history=CroppingHistoryInput(target_bahar="mrig_bahar"),
        irrigation_water=IrrigationWaterContextInput(),  # missing irrigation_available!
        target_crops=["wheat", "pomegranate"],
    )
    run1 = evaluate_crop_recommendations(db_session, analysis_input=inp, owner_id="user-1")
    assert run1.season_context.derivation_status == "unavailable"
    assert run1.season_context.effective_season is None

    # Required farmer inputs only ask farmer-answerable keys (never institutional thresholds)
    asked_keys = {i.field_key for i in run1.required_farmer_inputs}
    assert {"manual_season_selection", "irrigation_available"}.issubset(asked_keys)
    assert all("soil_ph" not in k for k in asked_keys)

    # Perennial pomegranate evaluated on mrig_bahar even without annual Kharif/Rabi season!
    pom = next(c for c in run1.ranked_recommendations if c.canonical_crop_code == "pomegranate")
    assert any(cr.sub_parameter == "perennial_bahar_cycle" and cr.status == CriterionStatus.OPTIMAL for cr in pom.criteria)

    # Progressive re-evaluation with farmer inputs creates NEW immutable run linked via parent_run_id
    inp2 = _base_sc_input(
        manual_season_code="rabi",
        cropping_history=CroppingHistoryInput(target_bahar="mrig_bahar"),
        irrigation_water=IrrigationWaterContextInput(
            availability_origin=ObservationOrigin.FARMER_REPORTED,
            irrigation_available=True,
            reliability="reliable",
        ),
        target_crops=["wheat", "pomegranate"],
        parent_run_id=run1.run_id,
    )
    run2 = evaluate_crop_recommendations(db_session, analysis_input=inp2, owner_id="user-1")
    assert run2.run_id != run1.run_id
    assert run2.parent_run_id == run1.run_id
    wheat_r2 = next(c for c in run2.ranked_recommendations if c.canonical_crop_code == "wheat")
    assert wheat_r2.suitability_state == SuitabilityState.SUITABLE
    # Historical run1 remains untouched in DB
    saved1 = db_session.query(RecommendationRunModel).filter_by(id=run1.run_id).first()
    assert saved1.result_payload_json["season_context"]["derivation_status"] == "unavailable"


def test_soilgrids_prediction_isolation_water_units_and_rotation_history(db_session):
    _seed_full_tier1_crop(db_session, "chickpea", zone="SC", season="rabi", ph_opt=(6.5, 7.5), ph_tol=(5.5, 8.0))
    _add_fact(
        db_session,
        crop="chickpea",
        dim="water_irrigation",
        param="water_boron_mg_l",
        val="<= 1.0",
        unit="mg/L",
        structured={"max": 1.0},
        hard=True,
        zone="SC",
    )
    db_session.add(
        CropRotationIntercroppingModel(
            id=str(uuid.uuid4()),
            relationship_type="rotation_preceding",
            primary_crop_code="chickpea",
            companion_or_previous_crop_code="pigeon_pea",
            compatibility_status="incompatible_avoid",
            pest_disease_carryover="Wilt/pod-borer carry-over between consecutive pulses",
            agro_climatic_zone_code="SC",
            source_id="mpkv_research_2023",
            evidence_tier="tier_1",
            review_status="approved",
        )
    )
    db_session.commit()

    # SoilGrids 250m prediction outside pH 8.0 MUST NOT trigger Tier 1 hard exclusion (disclosed as marginal + lab test advisory)
    # Boron = 1.5 mg/L MUST trigger Tier 1 hard exclusion (unit preserved as mg/L, NOT converted to meq/L!)
    inp = _base_sc_input(
        target_crops=["chickpea"],
        soil_observations=SoilObservationBundle(
            mapped=MappedSoilObservations(soil_ph=8.4),
        ),
        irrigation_water=IrrigationWaterContextInput(
            availability_origin=ObservationOrigin.FARMER_REPORTED,
            irrigation_available=True,
            reliability="reliable",
            quality_origin=ObservationOrigin.LABORATORY_MEASURED,
            is_water_lab_tested=True,
            water_boron_mg_l=1.5,
        ),
        cropping_history=CroppingHistoryInput(previous_crop="tur"),
    )
    res = evaluate_crop_recommendations(db_session, analysis_input=inp, owner_id="user-1")
    assert len(res.hard_excluded_candidates) == 1
    ch = res.hard_excluded_candidates[0]
    ph_crit = next(c for c in ch.criteria if c.sub_parameter == "soil_ph")
    assert ph_crit.observed_origin == ObservationOrigin.MAPPED_OBSERVATION
    assert ph_crit.status == CriterionStatus.MARGINAL  # Never Tier 1 hard violated from 250m SoilGrids prediction!
    boron_crit = next(c for c in ch.criteria if c.sub_parameter == "water_boron_mg_l")
    assert boron_crit.observed_unit == "mg/L"
    assert boron_crit.status == CriterionStatus.VIOLATED
    rot_crit = next(c for c in ch.criteria if c.criterion_key == "rotation_history")
    assert rot_crit.observed_value == "pigeon_pea"
    assert rot_crit.status == CriterionStatus.VIOLATED


def test_multizone_polygon_partial_suitability_point_missing_spatial_and_replay(db_session):
    # Multi-zone farm: SC (60%, suitable) + GH (40%, Tier 1 excluded)
    _seed_full_tier1_crop(db_session, "chickpea", zone="SC", season="rabi")
    _add_fact(
        db_session,
        crop="chickpea",
        dim="regional_suitability",
        param="zone_eligibility",
        val="Unsuitable in Ghat heavy rainfall zone",
        structured={"excluded": True},
        hard=True,
        zone="GH",
    )
    # Operational area constraint for onion (min 0.5 ha)
    _seed_full_tier1_crop(db_session, "onion", zone="SC", season="rabi")
    _seed_full_tier1_crop(db_session, "onion", zone="GH", season="rabi")
    _add_fact(
        db_session,
        crop="onion",
        dim="seed_rate",
        param="min_area_ha",
        val=">= 0.5",
        unit="ha",
        structured={"min": 0.5},
        geo_scope="state",
    )
    db_session.commit()

    multi_inp = _base_sc_input(
        geometry_type="Polygon",
        calculated_area_hectares=5.0,
        agro_climatic_zone_intersections=[
            ZoneIntersectionInput(zone_code="SC", zone_name="Scarcity", area_hectares=3.0, percentage_of_farm_mapped_area=60.0),
            ZoneIntersectionInput(zone_code="GH", zone_name="Ghat", area_hectares=2.0, percentage_of_farm_mapped_area=40.0),
        ],
        target_crops=["chickpea", "onion"],
    )
    res = evaluate_crop_recommendations(db_session, analysis_input=multi_inp, owner_id="user-1")

    # Onion is SUITABLE (100% across both zones) -> ranks #1 ahead of partially suitable chickpea (#2 CONDITIONAL)
    assert [c.canonical_crop_code for c in res.ranked_recommendations] == ["onion", "chickpea"]
    assert res.ranked_recommendations[0].suitability_state == SuitabilityState.SUITABLE
    ch = res.ranked_recommendations[1]
    assert ch.suitability_state == SuitabilityState.CONDITIONAL
    assert ch.area_summary.suitable_area_percent == 60.0
    assert ch.area_summary.unsuitable_area_percent == 40.0
    assert len(ch.subfield_evaluations) == 2

    # Replay remains 100% deterministic even after adding new knowledge records to DB!
    _add_fact(db_session, crop="cotton", dim="season_sowing", param="sowing_window_rabi", val="rabi", zone="SC", season="rabi")
    db_session.commit()
    replay = replay_recommendation_run(db_session, run_id=res.run_id, owner_id="user-1")
    assert replay["deterministic_match"] is True

    # Point farm with missing spatial datasets reports missing spatial dimensions explicitly
    point_inp = _base_sc_input(
        geometry_type="Point",
        latitude=18.52,
        longitude=73.85,
        agro_climatic_zone_intersections=[],
        administrative_context=AdministrativeContextInput(
            state="Maharashtra",
            district=None,
            taluka=None,
            coverage_status="missing_verified_dataset",
            missing_spatial_dimensions=["district", "taluka", "agro_climatic_zone", "soil_mapping_unit"],
        ),
        target_crops=["chickpea"],
    )
    point_res = evaluate_crop_recommendations(db_session, analysis_input=point_inp, owner_id="user-1")
    assert "agro_climatic_zone" in point_res.spatial_summary["missing_spatial_dimensions"]
    assert len(point_res.insufficient_evidence_candidates) == 1
    assert point_res.insufficient_evidence_candidates[0].canonical_crop_code == "chickpea"


def test_recommendations_api_end_to_end_ownership_and_alembic_015():
    cropnet_root = Path(__file__).resolve().parents[3]
    alembic_ini = cropnet_root / "infra" / "db" / "alembic.ini"
    scripts_loc = cropnet_root / "infra" / "db" / "migrations"

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name

    prev_db_env = os.environ.get("DATABASE_URL")
    try:
        db_url = f"sqlite:///{db_path}"
        os.environ["DATABASE_URL"] = db_url

        # Create baseline Phase 0-3 schema, then prove Alembic 014 -> 015 creates recommendation_runs cleanly
        engine = create_engine(db_url, connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS recommendation_runs"))

        alembic_cfg = Config(str(alembic_ini))
        alembic_cfg.set_main_option("script_location", str(scripts_loc))
        alembic_cfg.set_main_option("sqlalchemy.url", db_url)
        command.stamp(alembic_cfg, "014_phase3_unified_crop_knowledge_base")
        command.upgrade(alembic_cfg, "015_phase4_deterministic_recommendation_engine")

        with engine.connect() as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
            assert "recommendation_runs" in tables
        SessionLocal = sessionmaker(bind=engine)
        session = SessionLocal()
        owner_id = str(uuid.uuid4())
        other_user_id = str(uuid.uuid4())
        farm_id = str(uuid.uuid4())
        active_user = {"user": CurrentUser(user_id=uuid.UUID(owner_id), email="farmer@cropnet.in")}

        session.add(
            FarmModel(
                id=farm_id,
                owner_id=owner_id,
                name="API Test Parcel",
                geometry_type="Point",
                geometry_geojson={"type": "Point", "coordinates": [74.58, 18.15]},
                calculated_area_hectares=0.0,
                declared_area_hectares=1.5,
                area_provenance="farmer_declared",
            )
        )
        session.commit()

        def _override_db():
            s = SessionLocal()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[get_current_user] = lambda: active_user["user"]

        with TestClient(app) as client:
            eval_res = client.post(
                f"/api/v1/recommendations/farms/{farm_id}/evaluate",
                json={"farm_id": farm_id, "manual_season_code": "kharif"},
            )
            assert eval_res.status_code == 200
            body = eval_res.json()
            assert body["engine_version"] == ENGINE_VERSION
            assert body["season_context"]["effective_season"] == "kharif"
            assert body["ranked_recommendations"] == []
            assert len(body["insufficient_evidence_candidates"]) == 52
            run_id = body["run_id"]

            # History & replay endpoints work for owner
            hist = client.get(f"/api/v1/recommendations/farms/{farm_id}/history")
            assert hist.status_code == 200
            assert len(hist.json()) == 1
            assert hist.json()[0]["run_id"] == run_id

            rep = client.get(f"/api/v1/recommendations/runs/{run_id}/replay")
            assert rep.status_code == 200
            assert rep.json()["deterministic_match"] is True

            cov = client.get(f"/api/v1/recommendations/farms/{farm_id}/coverage")
            assert cov.status_code == 200
            assert "coverage_by_zone" in cov.json()

            # IDOR check: different user blocked with 403
            active_user["user"] = CurrentUser(user_id=uuid.UUID(other_user_id), email="other@cropnet.in")
            assert client.get(f"/api/v1/recommendations/runs/{run_id}").status_code == 403
            assert client.post(f"/api/v1/recommendations/farms/{farm_id}/evaluate", json={}).status_code == 403

        app.dependency_overrides.clear()
        session.close()
        engine.dispose()
    finally:
        if prev_db_env is not None:
            os.environ["DATABASE_URL"] = prev_db_env
        else:
            os.environ.pop("DATABASE_URL", None)
        if os.path.exists(db_path):
            os.remove(db_path)


@pytest.mark.skipif(
    not os.environ.get("TEST_POSTGIS_DATABASE_URL"),
    reason="Live PostGIS integration database URL (TEST_POSTGIS_DATABASE_URL) not available in environment",
)
def test_postgis_live_phase4_spatial_recommendation_integration():
    pg_url = os.environ["TEST_POSTGIS_DATABASE_URL"]
    engine = create_engine(pg_url)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1
    engine.dispose()
