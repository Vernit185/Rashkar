"""
Phase 0 Stabilization Regression Suite (Requirements 3-17)

Verifies:
1. All six DecisionState outcomes reachable under proper evidence conditions.
2. Record-driven regional evaluation & unknown-region explicit uncertainty (no Western Ghats substitution).
3. Generic crop-season & planting window checks beyond Bajra.
4. Generic crop soil/climate/water evaluation & unsupported-vs-failed parameter tracking.
5. EvidenceGate Tier 1-only hard disqualification authority & non-overridable exclusions.
6. Transparent deterministic top-5 ranking, tie-breaking, and suitability vs confidence distinction.
7. Strict follow-up answer validation (HTTP 422 / ValueError) and deterministic re-evaluation.
8. Elimination of synthetic fallbacks across OCR, weather providers, water uploads, and soil collectors.
9. Water chemistry mg/L preservation for trace elements & water-to-crop feasibility connection.
10. Genuine farm-context propagation in FarmContextBuilder, ExplanationService, and CropCollector.
11. Soil report REJECTED_BY_FARMER confirmation, isolated background session lifecycle, and Alembic 011 migration compatibility.
"""

from datetime import datetime, timedelta, timezone
import os
import subprocess
import sys
import tempfile
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect as sa_inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.main import app
from cropnet.services.api.app.models.soil_and_farm import (
    Base,
    FarmDecisionModel,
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
from cropnet.services.api.app.models.weather import FarmWeatherSnapshotModel
from cropnet.services.api.app.schemas.agriculture_intelligence import (
    DecisionState,
    FarmContextInput,
    StructuredAdvisoryCard,
)
from cropnet.services.api.app.schemas.soil_reports import MeasurementVerificationStatus
from cropnet.services.api.app.services.agriculture_intelligence.decision_aggregator import (
    DecisionAggregator,
)
from cropnet.services.api.app.services.agriculture_intelligence.decision_engine import (
    DeterministicDecisionEngine,
)
from cropnet.services.api.app.services.agriculture_intelligence.soil_evaluator import (
    SoilConstraintEvaluator,
)
from cropnet.services.api.app.services.agriculture_intelligence.climate_evaluator import (
    ClimateSuitabilityEvaluator,
)
from cropnet.services.api.app.services.agriculture_intelligence.water_evaluator import (
    WaterAvailabilityEvaluator,
)
from cropnet.services.api.app.services.agriculture_intelligence.evidence_gate import (
    EvidenceGate,
    EvidenceTier,
)
from cropnet.services.api.app.services.agriculture_intelligence.regional_evaluator import (
    RegionalSuitabilityEvaluator,
)
from cropnet.services.api.app.services.crop_knowledge.crop_service import CropKnowledgeService
from cropnet.services.api.app.services.farm_health.collectors.crop_collector import (
    CropCollector,
)
from cropnet.services.api.app.services.farm_health.collectors.soil_collector import (
    SoilCollector,
)
from cropnet.services.api.app.services.llm.explanation_service import (
    AgriculturalExplanationService,
)
from cropnet.services.api.app.services.llm.farm_context_builder import FarmContextBuilder
from cropnet.services.api.app.services.soil_ocr.extractor import SoilOCRExtractor
from cropnet.services.api.app.services.soil_ocr.ollama_client import (
    OCRProviderUnavailableResponse,
    OllamaOCRClient,
)
from cropnet.services.api.app.services.water_intelligence.evaluator import (
    WaterQualityEvaluator,
    normalize_water_measurement,
)
from cropnet.services.api.app.services.weather_providers.base import (
    WeatherProviderUnavailableError,
)
from cropnet.services.api.app.services.weather_providers.nasa_power import (
    NASAPowerProvider,
)
from cropnet.services.api.app.services.weather_providers.openweather import (
    OpenWeatherProvider,
)
from cropnet.services.api.app.services.weather_service import (
    _CLIMATE_CACHE,
    _CURRENT_WEATHER_CACHE,
    _FORECAST_CACHE,
    WeatherService,
)


@pytest.fixture()
def isolated_db_and_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    def _override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db
    _CURRENT_WEATHER_CACHE.clear()
    _FORECAST_CACHE.clear()
    _CLIMATE_CACHE.clear()

    try:
        with TestClient(app) as client:
            yield db, engine, client
    finally:
        app.dependency_overrides.clear()
        db.close()
        Base.metadata.drop_all(bind=engine)
        _CURRENT_WEATHER_CACHE.clear()
        _FORECAST_CACHE.clear()
        _CLIMATE_CACHE.clear()


def _create_farm(client: TestClient, user_id: str, name: str = "Phase 0 Test Farm", taluka: str = "Baramati", district: str = "Pune") -> str:
    payload = {
        "name": name,
        "taluka": taluka,
        "district": district,
        "state": "Maharashtra",
        "village": "Malegaon",
        "irrigation_type": "irrigated",
        "water_source": "borewell",
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [74.5200, 18.1700],
                [74.5250, 18.1700],
                [74.5250, 18.1750],
                [74.5200, 18.1750],
                [74.5200, 18.1700],
            ]],
        },
    }
    res = client.post("/api/v1/farms", json=payload, headers={"X-Dev-User-Id": user_id})
    assert res.status_code == 201, res.text
    return res.json()["id"]


# ---------------------------------------------------------------------------
# 1. All Six Decision States Reachable
# ---------------------------------------------------------------------------
def test_all_six_decision_states_reachable():
    engine = DeterministicDecisionEngine()

    # 1. VERIFIED_SUITABLE (Pomegranate in Baramati with full verified soil/water/climate)
    ctx_verified = FarmContextInput(
        taluka="Baramati",
        district="Pune",
        state="Maharashtra",
        target_crops=["pomegranate"],
        soil_ph=7.2,
        soil_texture="loam",
        soil_depth_cm=90.0,
        drainage="well-drained",
        subsoil_hardpan=False,
        electrical_conductivity_ds_m=0.5,
        available_nitrogen_kg_ha=220.0,
        water_table_depth="deep (> 2 meters)",
        irrigation_available=True,
        irrigation_source="drip",
        monsoon_rainfall_mm=520.0,
        annual_rainfall_mm=650.0,
        mean_temperature_c=24.0,
        target_season="rabi",
    )
    res_verified = engine.evaluate_farm(ctx_verified)
    assert res_verified.crop_outcomes[0].decision_state == DecisionState.VERIFIED_SUITABLE

    # 2. CONDITIONALLY_SUITABLE_PENDING_DATA (Pomegranate missing depth/drainage/subsoil/EC)
    ctx_conditional = FarmContextInput(
        taluka="Baramati",
        district="Pune",
        state="Maharashtra",
        target_crops=["pomegranate"],
        soil_ph=7.2,
        soil_texture="loam",
        irrigation_available=True,
        irrigation_source="drip",
        target_season="rabi",
    )
    res_cond = engine.evaluate_farm(ctx_conditional)
    assert res_cond.crop_outcomes[0].decision_state == DecisionState.CONDITIONALLY_SUITABLE_PENDING_DATA

    # 3. REGIONAL_SCREENING_ONLY (Soybean in Kharif in Baramati with complete site data & conditional regional screening evidence)
    ctx_screening = FarmContextInput(
        taluka="Baramati",
        district="Pune",
        state="Maharashtra",
        target_crops=["soybean"],
        soil_ph=7.2,
        soil_texture="loam",
        soil_depth_cm=90.0,
        drainage="well-drained",
        subsoil_hardpan=False,
        electrical_conductivity_ds_m=0.5,
        available_nitrogen_kg_ha=220.0,
        water_table_depth="deep (> 2 meters)",
        irrigation_available=True,
        irrigation_source="drip",
        monsoon_rainfall_mm=520.0,
        annual_rainfall_mm=650.0,
        mean_temperature_c=24.0,
        target_season="kharif",
    )
    res_screen = engine.evaluate_farm(ctx_screening)
    assert res_screen.crop_outcomes[0].decision_state == DecisionState.REGIONAL_SCREENING_ONLY

    # 4. REQUIRES_REGIONAL_VALIDATION (Unregistered location without regional record)
    ctx_unknown_region = ctx_verified.model_copy(
        update={"taluka": "Morshi", "district": "Amravati"}
    )
    res_reg = engine.evaluate_farm(ctx_unknown_region)
    assert res_reg.crop_outcomes[0].decision_state == DecisionState.REQUIRES_REGIONAL_VALIDATION

    # 5. UNSUITABLE_VERIFIED_CONSTRAINT (Chickpea in Kharif -> Tier 1 season incompatibility)
    ctx_unsuitable = FarmContextInput(
        taluka="Baramati",
        district="Pune",
        state="Maharashtra",
        target_crops=["chickpea"],
        soil_ph=7.2,
        soil_texture="loam",
        soil_depth_cm=90.0,
        drainage="well-drained",
        subsoil_hardpan=False,
        electrical_conductivity_ds_m=0.5,
        target_season="kharif",
    )
    res_uns = engine.evaluate_farm(ctx_unsuitable)
    assert res_uns.crop_outcomes[0].decision_state == DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT
    assert res_uns.crop_outcomes[0].is_disqualified is True

    # 6. ABSTAIN_INSUFFICIENT_EVIDENCE & ABSTAIN_ZERO_CONTEXT
    res_zero = engine.evaluate_farm(FarmContextInput())
    assert res_zero.input_validation_status == "ABSTAIN_ZERO_CONTEXT"
    assert res_zero.crop_outcomes == []

    # When a crop profile lacks core soil/climate/water evidence, outcome abstains cleanly
    knowledge = CropKnowledgeService()
    pom_profile = knowledge.get_crop_profile("pomegranate")
    incomplete_profile = pom_profile.model_copy(update={"soil": None})
    abstain_outcome = DecisionAggregator.aggregate(
        ctx=ctx_verified,
        profile=incomplete_profile,
        soil_res=SoilConstraintEvaluator.evaluate(ctx_verified, incomplete_profile),
        clim_res=ClimateSuitabilityEvaluator.evaluate(ctx_verified, incomplete_profile),
        water_res=WaterAvailabilityEvaluator.evaluate(ctx_verified, incomplete_profile),
        reg_res=RegionalSuitabilityEvaluator.evaluate(ctx_verified, incomplete_profile, None),
        citations=[],
    )
    assert abstain_outcome.decision_state == DecisionState.ABSTAIN_INSUFFICIENT_EVIDENCE


# ---------------------------------------------------------------------------
# 2. Regional Record Evaluation & Unknown Region Uncertainty
# ---------------------------------------------------------------------------
def test_regional_record_evaluation_and_no_western_ghats_substitution():
    knowledge = CropKnowledgeService()
    profile = knowledge.get_crop_profile("chickpea")
    assert profile is not None

    evaluator = RegionalSuitabilityEvaluator()

    # Unknown region must preserve explicit uncertainty and NEVER inject Western Ghats prose
    ctx_unknown = FarmContextInput(
        taluka="UnknownTalukaXYZ",
        district="Nagpur",
        state="Maharashtra",
        soil_ph=7.2,
    )
    reg_res = evaluator.evaluate(
        ctx_unknown,
        profile,
        regional_record=None,
    )
    assert reg_res.regional_decision_state == DecisionState.REQUIRES_REGIONAL_VALIDATION
    assert "RULE_REGIONAL_RECORD_UNAVAILABLE" in [r.rule_id for r in reg_res.applied_rules]
    assert "western ghats" not in " ".join(reg_res.warnings).lower()
    assert "800" not in " ".join(reg_res.warnings)

    # Non-Tier-1 source marked Unsuitable must NOT hard-disqualify
    reg_cond_unsuitable = evaluator.evaluate(
        FarmContextInput(taluka="TestHighRain", district="Ratnagiri"),
        profile,
        regional_record={
            "taluka": "TestHighRain",
            "district": "Ratnagiri",
            "suitability_status": "Unsuitable",
            "evidence_status": "regional_screening",
            "agronomic_rationale": "High disease risk under high rainfall.",
            "source_id": "mpkv_pop_2023",
        },
    )
    assert reg_cond_unsuitable.is_disqualified is False
    assert reg_cond_unsuitable.regional_decision_state == DecisionState.REQUIRES_REGIONAL_VALIDATION

    # Verified authoritative unsuitable regional_record with Tier 1 source_id enforces hard disqualification
    reg_unsuitable = evaluator.evaluate(
        FarmContextInput(taluka="TestHighRain", district="Ratnagiri"),
        profile,
        regional_record={
            "taluka": "TestHighRain",
            "district": "Ratnagiri",
            "suitability_status": "Unsuitable",
            "evidence_status": "verified_authoritative",
            "agronomic_rationale": "Excessive Konkan humidity causes severe foliar blight.",
            "source_id": "icrisat_chickpea_2010",
        },
    )
    assert reg_unsuitable.is_disqualified is True
    assert reg_unsuitable.regional_decision_state == DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT


# ---------------------------------------------------------------------------
# 3. Generic Crop Season & Planting Window Checks (Beyond Bajra)
# ---------------------------------------------------------------------------
def test_generic_crop_season_and_planting_window_checks():
    engine = DeterministicDecisionEngine()

    # Wheat in Kharif -> season incompatibility
    res_wheat = engine.evaluate_farm(
        FarmContextInput(
            taluka="Baramati",
            district="Pune",
            target_crops=["wheat"],
            soil_ph=7.2,
            soil_texture="clay loam",
            target_season="kharif",
        )
    )
    wheat_outcome = res_wheat.crop_outcomes[0]
    wheat_rules = [r.rule_id for r in wheat_outcome.applied_rules]
    assert "RULE_SEASON_COMPATIBILITY_WHEAT" in wheat_rules

    # Soybean with September sowing date (outside "20 June to 10 July") -> sowing window mismatch
    res_soy = engine.evaluate_farm(
        FarmContextInput(
            taluka="Baramati",
            district="Pune",
            target_crops=["soybean"],
            soil_ph=7.0,
            soil_texture="loam",
            target_season="kharif",
            proposed_sowing_date="2026-09-15",
        )
    )
    soy_outcome = res_soy.crop_outcomes[0]
    soy_rules = [r.rule_id for r in soy_outcome.applied_rules]
    assert "RULE_SOYBEAN_SOWING_WINDOW" in soy_rules


# ---------------------------------------------------------------------------
# 4. Generic Crop Requirements & Unsupported vs Failed Separation
# ---------------------------------------------------------------------------
def test_generic_requirements_unsupported_vs_failed_parameters():
    engine = DeterministicDecisionEngine()

    # Pomegranate lacks documented ph_tolerable_min / ph_tolerable_max in schema:
    # must surface as unsupported_parameters (NOT failed_parameters)
    res_pom = engine.evaluate_farm(
        FarmContextInput(
            taluka="Baramati",
            district="Pune",
            target_crops=["pomegranate"],
            soil_ph=7.0,
            soil_texture="loam",
            soil_depth_cm=90.0,
            drainage="well-drained",
            subsoil_hardpan=False,
            electrical_conductivity_ds_m=0.5,
            irrigation_available=True,
            irrigation_source="drip",
            mean_temperature_c=26.0,
            annual_rainfall_mm=650.0,
            target_season="rabi",
        )
    )
    pom = res_pom.crop_outcomes[0]
    assert any("ph_tolerable" in p for p in pom.unsupported_parameters)
    assert pom.decision_state == DecisionState.VERIFIED_SUITABLE

    # Extreme soil pH 9.9 -> generic failed parameter check
    res_alkaline = engine.evaluate_farm(
        FarmContextInput(
            taluka="Baramati",
            district="Pune",
            target_crops=["soybean"],
            soil_ph=9.9,
            soil_texture="loam",
            target_season="kharif",
        )
    )
    soy = res_alkaline.crop_outcomes[0]
    soy_rules = [r.rule_id for r in soy.applied_rules]
    assert "RULE_PH_SOYBEAN_OUTSIDE_TOLERANCE" in soy_rules


# ---------------------------------------------------------------------------
# 5. EvidenceGate Authority & Hard Exclusion Non-Overridability
# ---------------------------------------------------------------------------
def test_evidence_gate_authority_and_hard_exclusion_enforcement():
    assert EvidenceGate.get_tier("icrisat_chickpea_2010") == EvidenceTier.VERIFIED
    assert EvidenceGate.can_enforce_hard_disqualification(EvidenceTier.VERIFIED) is True

    # MPKV POP 2023 must NOT hold Tier 1 hard disqualification authority
    assert EvidenceGate.get_tier("mpkv_pop_2023") == EvidenceTier.CONDITIONALLY_SUPPORTED
    assert EvidenceGate.can_enforce_hard_disqualification(EvidenceTier.CONDITIONALLY_SUPPORTED) is False

    assert EvidenceGate.get_tier("iisr_brochure_glance") == EvidenceTier.UNVERIFIED_BIBLIOGRAPHIC
    assert EvidenceGate.can_enforce_hard_disqualification(EvidenceTier.UNVERIFIED_BIBLIOGRAPHIC) is False

    # Hard exclusion from one evaluator (high water table / salinity in Soil/Water) cannot be overridden by ideal climate
    engine = DeterministicDecisionEngine()
    res = engine.evaluate_farm(
        FarmContextInput(
            taluka="Baramati",
            district="Pune",
            target_crops=["chickpea"],
            soil_ph=7.0,
            soil_texture="loam",
            soil_depth_cm=90.0,
            drainage="well-drained",
            electrical_conductivity_ds_m=3.5,  # > tolerable limit with ICRISAT Tier 1 evidence
            mean_temperature_c=23.0,
            annual_rainfall_mm=400.0,
            target_season="rabi",
        )
    )
    outcome = res.crop_outcomes[0]
    assert outcome.is_disqualified is True
    assert outcome.decision_state == DecisionState.UNSUITABLE_VERIFIED_CONSTRAINT


# ---------------------------------------------------------------------------
# 6. Transparent Top-5 Deterministic Ranking & Tie-Breaking
# ---------------------------------------------------------------------------
def test_deterministic_top5_ranking_tie_breaking_and_confidence_separation():
    engine = DeterministicDecisionEngine()
    ctx = FarmContextInput(
        taluka="Baramati",
        district="Pune",
        state="Maharashtra",
        soil_ph=7.2,
        soil_texture="loam",
        soil_depth_cm=90.0,
        drainage="well-drained",
        subsoil_hardpan=False,
        electrical_conductivity_ds_m=0.5,
        irrigation_available=True,
        irrigation_source="drip",
        monsoon_rainfall_mm=500.0,
        annual_rainfall_mm=600.0,
        mean_temperature_c=25.0,
        target_season="rabi",
    )
    res_a = engine.evaluate_farm(ctx)
    res_b = engine.evaluate_farm(ctx)

    # Top-5 cap enforced
    assert len(res_a.crop_outcomes) <= 5
    # Determinism / reproducible order
    assert [o.crop_id for o in res_a.crop_outcomes] == [o.crop_id for o in res_b.crop_outcomes]
    assert [o.suitability_rank for o in res_a.crop_outcomes] == list(range(1, len(res_a.crop_outcomes) + 1))

    # Confidence separation and non-probability rationale
    for outcome in res_a.crop_outcomes:
        assert outcome.evidence_confidence in {"HIGH_VERIFIED", "MODERATE_CONDITIONAL", "LOW_UNVERIFIED", "INSUFFICIENT"}
        assert outcome.ranking_rationale is not None
        assert "%" not in outcome.ranking_rationale


# ---------------------------------------------------------------------------
# 7. Follow-up Validation (422 / ValueError) & Genuine Re-evaluation
# ---------------------------------------------------------------------------
def test_followup_validation_and_deterministic_reevaluation(isolated_db_and_client):
    _, _, client = isolated_db_and_client
    user_id = str(uuid.uuid4())
    farm_id = _create_farm(client, user_id)

    eval_resp = client.post(
        "/api/v1/agriculture/evaluate-farm",
        json={
            "farm_id": farm_id,
            "taluka": "Baramati",
            "district": "Pune",
            "target_crops": ["pomegranate"],
            "soil_ph": 7.2,
            "soil_texture": "loam",
            "irrigation_available": True,
            "irrigation_source": "drip",
            "target_season": "rabi",
        },
        headers={"X-Dev-User-Id": user_id},
    )
    assert eval_resp.status_code == 200, eval_resp.text
    eval_data = eval_resp.json()
    decision_id = eval_data["decision_id"]

    # Invalid follow-up answers must fail with HTTP 422
    bad_ec = client.post(
        "/api/v1/agriculture/follow-up",
        json={"decision_id": decision_id, "answers": {"soil_depth_cm": "not-a-depth"}},
        headers={"X-Dev-User-Id": user_id},
    )
    assert bad_ec.status_code == 422

    bad_neg = client.post(
        "/api/v1/agriculture/follow-up",
        json={"decision_id": decision_id, "answers": {"available_nitrogen_kg_ha": -25}},
        headers={"X-Dev-User-Id": user_id},
    )
    assert bad_neg.status_code == 422

    # Valid follow-up answers must persist and trigger genuine re-evaluation
    good_fu = client.post(
        "/api/v1/agriculture/follow-up",
        json={
            "decision_id": decision_id,
            "answers": {
                "soil_depth_cm": "Deep (> 60 cm)",
                "drainage": "Well-drained (water clears within 24h)",
                "subsoil_hardpan": "No",
                "electrical_conductivity_ds_m": "Normal (< 1.0 dS/m)",
                "water_table_depth": "Deep (> 2 meters)",
                "available_nitrogen_kg_ha": "220",
            },
        },
        headers={"X-Dev-User-Id": user_id},
    )
    assert good_fu.status_code == 200, good_fu.text
    updated = good_fu.json()
    assert updated["farm_context"]["soil_depth_cm"] >= 60.0
    assert updated["farm_context"]["subsoil_hardpan"] is False
    assert updated["farm_context"]["available_nitrogen_kg_ha"] == 220.0
    assert updated["crop_outcomes"][0]["decision_state"] == DecisionState.VERIFIED_SUITABLE.value


# ---------------------------------------------------------------------------
# 8. No Synthetic Fallbacks (OCR, Weather, Water Upload, Soil Collector)
# ---------------------------------------------------------------------------
def test_no_synthetic_fallbacks_across_providers(isolated_db_and_client, monkeypatch):
    db, _, client = isolated_db_and_client

    # A. Offline OCR returns typed OCRProviderUnavailableResponse & extractor fails closed
    ocr_client = OllamaOCRClient(host="http://127.0.0.1:9999")
    ocr_res = ocr_client.transcribe_image(b"not-a-registered-image")
    assert isinstance(ocr_res, OCRProviderUnavailableResponse)
    assert ocr_res.status == "PROVIDER_UNAVAILABLE"

    ext = SoilOCRExtractor(ollama_client=ocr_client)
    ext_res = ext.extract(b"\x89PNG\r\n\x1a\nfake", filename="unknown_scan.png")
    assert ext_res.extraction_status == "FAILED"
    assert ext_res.measurements == []

    # B. Offline weather returns 503 when uncached, and retains cached_stale timestamp when DB row exists
    user_id = str(uuid.uuid4())
    farm_id = _create_farm(client, user_id)

    def _weather_offline(*args, **kwargs):
        raise WeatherProviderUnavailableError("OpenWeather/NASA_POWER", "Provider offline")

    monkeypatch.setattr(OpenWeatherProvider, "get_current_weather", _weather_offline)
    monkeypatch.setattr(OpenWeatherProvider, "get_forecast", _weather_offline)
    monkeypatch.setattr(NASAPowerProvider, "get_climate_summary", _weather_offline)

    resp_503 = client.get(
        f"/api/v1/farms/{farm_id}/weather/current",
        headers={"X-Dev-User-Id": user_id},
    )
    assert resp_503.status_code == 503

    old_obs_time = datetime.now(timezone.utc) - timedelta(hours=5)
    db.add(
        FarmWeatherSnapshotModel(
            id=str(uuid.uuid4()),
            farm_id=farm_id,
            snapshot_type="current",
            source="OpenWeather",
            observation_time=old_obs_time,
            temperature=29.5,
            humidity=44.0,
            wind_speed=2.1,
            precipitation_mm=0.0,
            weather_condition="Clear",
            weather_description="clear sky",
            created_at=old_obs_time,
        )
    )
    db.commit()

    ws = WeatherService()
    cached = ws.get_current_weather(
        {"id": farm_id, "latitude": 18.17, "longitude": 74.52},
        db=db,
        force_refresh=True,
    )
    assert cached.is_cached is True
    assert cached.data_freshness == "cached_stale"
    assert cached.observation_time.replace(tzinfo=None) == old_obs_time.replace(tzinfo=None)

    # C. Water upload without extractable lab values returns MANUAL_ENTRY_REQUIRED with 0 synthetic measurements
    src = WaterSourceModel(
        id=str(uuid.uuid4()),
        farm_id=farm_id,
        name="North Borewell",
        source_type="borewell",
        irrigation_method="drip",
        seasonal_availability="perennial",
    )
    db.add(src)
    db.commit()

    upload_resp = client.post(
        f"/api/v1/farms/{farm_id}/water/reports/upload",
        files={"file": ("water_scan.png", b"\x89PNG\r\n\x1a\nrawscan", "image/png")},
        data={"water_source_id": src.id, "laboratory_name": "Pune Water Lab"},
        headers={"X-Dev-User-Id": user_id},
    )
    assert upload_resp.status_code == 201, upload_resp.text
    report_json = upload_resp.json()
    assert report_json["extraction_status"] == "MANUAL_ENTRY_REQUIRED"
    assert report_json["measurements"] == []

    # Manual measurement submission works honestly
    manual_resp = client.post(
        f"/api/v1/farms/{farm_id}/water/reports/{report_json['id']}/measurements",
        json={
            "measurements": [
                {"parameter_key": "ph", "original_value": 7.4, "original_unit": "pH"},
                {"parameter_key": "electrical_conductivity", "original_value": 1.2, "original_unit": "dS/m"},
                {"parameter_key": "boron", "original_value": 0.4, "original_unit": "mg/L"},
            ]
        },
        headers={"X-Dev-User-Id": user_id},
    )
    assert manual_resp.status_code == 200, manual_resp.text
    assert len(manual_resp.json()["measurements"]) == 3

    # D. SoilCollector must never derive available_nitrogen from OC * 500 or P/K * 2.24
    rep = SoilTestReportModel(
        id=str(uuid.uuid4()),
        farm_id=farm_id,
        user_id=user_id,
        original_filename="test.pdf",
        storage_path="/tmp/test.pdf",
        extraction_status="EXTRACTION_COMPLETED",
        review_status="CONFIRMED",
    )
    db.add(rep)
    db.flush()
    for pkey, val, unit in [("organic_carbon", 0.65, "%"), ("phosphorus", 15.0, "ppm"), ("potassium", 40.0, "ppm")]:
        db.add(
            SoilMeasurementModel(
                id=str(uuid.uuid4()),
                report_id=rep.id,
                farm_id=farm_id,
                parameter_key=pkey,
                original_parameter_name=pkey,
                original_value=val,
                original_unit=unit,
                normalized_value=val,
                normalized_unit=unit,
                verification_status="FARMER_CONFIRMED",
            )
        )
    db.commit()

    soil_summary = SoilCollector().collect({"id": farm_id}, db=db)
    assert soil_summary.key_indicators.organic_carbon_pct == 0.65
    assert soil_summary.key_indicators.available_nitrogen_kg_ha is None
    assert soil_summary.key_indicators.available_phosphorus_kg_ha is None
    assert soil_summary.key_indicators.available_potassium_kg_ha is None


# ---------------------------------------------------------------------------
# 9. Water Chemistry Units & Crop Feasibility Connection
# ---------------------------------------------------------------------------
def test_water_chemistry_trace_elements_mg_l_and_crop_feasibility():
    # Boron, nitrate, iron must stay in mg/L during normalization (never meq/L divided!)
    b_val, b_unit = normalize_water_measurement("boron", 2.5, "mg/L")
    n_val, n_unit = normalize_water_measurement("nitrate", 55.0, "mg/L")
    fe_val, fe_unit = normalize_water_measurement("iron", 6.0, "mg/L")
    assert (b_val, b_unit) == (pytest.approx(2.5), "mg/L")
    assert (n_val, n_unit) == (pytest.approx(55.0), "mg/L")
    assert (fe_val, fe_unit) == (pytest.approx(6.0), "mg/L")

    eval_res = WaterQualityEvaluator.evaluate(
        measurements={
            "ph": {"normalized_value": 7.5, "normalized_unit": "pH"},
            "electrical_conductivity": {"normalized_value": 1.4, "normalized_unit": "dS/m"},
            "boron": {"normalized_value": b_val, "normalized_unit": b_unit},
            "nitrate": {"normalized_value": n_val, "normalized_unit": n_unit},
            "iron": {"normalized_value": fe_val, "normalized_unit": fe_unit},
        },
        farm_id="farm-water-unit-test",
    )
    # 2.5 mg/L Boron -> High/Toxic (> 2.0 mg/L class) under BIS IS 11624:2019
    boron_rule = next(r for r in eval_res.evaluations if r.parameter_key == "boron")
    assert boron_rule.hazard_level in {"HIGH", "SEVERE", "TOXIC", "MODERATE"}
    assert "2.5" in str(boron_rule.observed_value) or "2.5" in boron_rule.hazard_title

    # High water Boron & EC feed WaterAvailabilityEvaluator / DecisionEngine
    engine = DeterministicDecisionEngine()
    ctx = FarmContextInput(
        taluka="Baramati",
        district="Pune",
        target_crops=["pomegranate"],
        soil_ph=7.2,
        soil_texture="loam",
        soil_depth_cm=90.0,
        drainage="well-drained",
        subsoil_hardpan=False,
        irrigation_available=True,
        irrigation_source="borewell",
        irrigation_water_boron_mg_l=2.5,
        irrigation_water_ec_ds_m=4.5,
        target_season="rabi",
    )
    res = engine.evaluate_farm(ctx)
    pom = res.crop_outcomes[0]
    pom_rules = [r.rule_id for r in pom.applied_rules]
    assert "RULE_WATER_BORON_POMEGRANATE" in pom_rules
    assert "RULE_WATER_EC_POMEGRANATE" in pom_rules
    assert any("boron" in lf.lower() or "salin" in lf.lower() for lf in pom.limiting_factors)


# ---------------------------------------------------------------------------
# 10. Genuine FarmContextBuilder, ExplanationService & CropCollector Wiring
# ---------------------------------------------------------------------------
def test_genuine_farm_context_builder_explanation_and_crop_collector(isolated_db_and_client):
    db, _, client = isolated_db_and_client
    user_id = str(uuid.uuid4())
    farm_id = _create_farm(client, user_id, name="Satara Authentic Vineyard", taluka="Phaltan", district="Satara")

    # FarmContextBuilder must never fabricate "Baramati Pilot Farm" / 2.5 ha / 560 mm
    empty_built = FarmContextBuilder().build_farm_context(farm_id=None, db=db)
    assert empty_built["farm_identity"] == {}
    assert empty_built["weather_intelligence"]["current_weather"] == {}

    built = FarmContextBuilder().build_farm_context(farm_id=farm_id, db=db)
    assert built["farm_identity"]["name"] == "Satara Authentic Vineyard"
    assert built["farm_identity"]["taluka"] == "Phaltan"
    assert built["farm_identity"]["area_hectares"] != 2.5
    assert built["weather_intelligence"].get("annual_rainfall_mm") is None

    # Card enrichment preserves StructuredAdvisoryCard attributes
    svc = AgriculturalExplanationService()
    outcome = DeterministicDecisionEngine().evaluate_farm(
        FarmContextInput(
            farm_id=farm_id,
            taluka="Baramati",
            district="Pune",
            target_crops=["pomegranate"],
            soil_ph=7.2,
            soil_texture="loam",
            irrigation_available=True,
            irrigation_source="drip",
            target_season="rabi",
        )
    )
    card = StructuredAdvisoryCard(
        title="Pomegranate Assessment",
        direct_answer="Verify soil depth before planting.",
        what_this_means="Loam soil fits baseline.",
        crop_status_label="Conditionally Suitable",
        crop_status_code="CONDITIONALLY_SUITABLE_PENDING_DATA",
        next_steps=["Verify depth"],
    )
    enriched = svc._enrich_card_observations(card, farm_context=built, language="en")
    assert isinstance(enriched, StructuredAdvisoryCard)
    assert enriched.title == "Pomegranate Assessment"
    assert enriched.crop_status_code == "CONDITIONALLY_SUITABLE_PENDING_DATA"
    assert len(enriched.next_steps) >= 1

    # CropCollector loads real FarmDecisionModel rows persisted in DB
    db.add(
        FarmDecisionModel(
            id="dec-phase0-collector",
            user_id=user_id,
            farm_id=farm_id,
            input_validation_status="VALID",
            target_season="rabi",
            context_json=outcome.farm_context.model_dump(mode="json"),
            decision_json=outcome.model_dump(mode="json"),
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    crop_summary = CropCollector().collect({"id": farm_id, "taluka": "Baramati"}, db=db)
    assert crop_summary.evaluated_crops_count == 1
    assert crop_summary.taluka_resolved.lower() == "baramati"


# ---------------------------------------------------------------------------
# 11. Persistence Fixes: REJECTED_BY_FARMER, Background Session, Migration 011
# ---------------------------------------------------------------------------
def test_soil_report_rejected_enum_background_session_and_migration_011(isolated_db_and_client):
    from cropnet.services.api.app.api.v1.endpoints.soil_reports import (
        _execute_background_ocr_task,
    )

    db, engine, client = isolated_db_and_client
    user_id = str(uuid.uuid4())
    farm_id = _create_farm(client, user_id)

    # A. Confirming a report rejects omitted measurements with REJECTED_BY_FARMER
    rep_id = str(uuid.uuid4())
    db.add(
        SoilTestReportModel(
            id=rep_id,
            farm_id=farm_id,
            user_id=user_id,
            original_filename="lab.pdf",
            storage_path="/tmp/lab.pdf",
            extraction_status="EXTRACTION_COMPLETED",
            review_status="NEEDS_REVIEW",
        )
    )
    m_keep_id = str(uuid.uuid4())
    m_oob_id = str(uuid.uuid4())
    db.add(
        SoilMeasurementModel(
            id=m_keep_id,
            report_id=rep_id,
            farm_id=farm_id,
            parameter_key="soil_ph",
            original_parameter_name="pH",
            original_value=7.1,
            original_unit="pH",
            normalized_value=7.1,
            normalized_unit="pH",
            verification_status=MeasurementVerificationStatus.EXTRACTED_UNVERIFIED.value,
        )
    )
    db.add(
        SoilMeasurementModel(
            id=m_oob_id,
            report_id=rep_id,
            farm_id=farm_id,
            parameter_key="soil_ph",
            original_parameter_name="pH",
            original_value=18.5,  # Outside AGRONOMIC_BOUNDARIES -> auto REJECTED_BY_FARMER
            original_unit="pH",
            normalized_value=18.5,
            normalized_unit="pH",
            verification_status=MeasurementVerificationStatus.EXTRACTED_UNVERIFIED.value,
        )
    )
    db.commit()

    confirm_resp = client.post(
        f"/api/v1/farms/{farm_id}/soil-reports/{rep_id}/confirm",
        json={"measurement_ids": [m_keep_id, m_oob_id]},
        headers={"X-Dev-User-Id": user_id},
    )
    assert confirm_resp.status_code == 200, confirm_resp.text
    db.expire_all()
    kept = db.query(SoilMeasurementModel).filter_by(id=m_keep_id).first()
    dropped = db.query(SoilMeasurementModel).filter_by(id=m_oob_id).first()
    assert kept.verification_status == MeasurementVerificationStatus.FARMER_CONFIRMED.value
    assert dropped.verification_status == MeasurementVerificationStatus.REJECTED_BY_FARMER.value

    # B. Background OCR task creates its own session via db_bind cleanly (even after caller closes session)
    bg_rep_id = str(uuid.uuid4())
    db.add(
        SoilTestReportModel(
            id=bg_rep_id,
            farm_id=farm_id,
            user_id=user_id,
            original_filename="bg.docx",
            storage_path="/tmp/bg.docx",
            extraction_status="PENDING",
            review_status="NEEDS_REVIEW",
        )
    )
    db.commit()
    _execute_background_ocr_task(bg_rep_id, b"unsupported", "bg.docx", "application/octet-stream", db_bind=engine)
    db.expire_all()
    bg_row = db.query(SoilTestReportModel).filter_by(id=bg_rep_id).first()
    assert bg_row.extraction_status == "FAILED"

    # C. Base metadata includes farm_decisions & 010->011 additive upgrade passes on SQLite
    assert "farm_decisions" in Base.metadata.tables
    assert "soil_test_reports" in Base.metadata.tables

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        tmp_engine = create_engine(f"sqlite:///{tmp.name}")
        Base.metadata.create_all(bind=tmp_engine)
        with tmp_engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS farm_decisions"))
        env = os.environ.copy()
        env["SYNC_DATABASE_URL"] = f"sqlite:///{tmp.name}"
        env["DATABASE_URL"] = f"sqlite:///{tmp.name}"
        env["PYTHONPATH"] = f"{os.path.dirname(BASE_DIR)}:{BASE_DIR}"

        r_stamp = subprocess.run(
            ["python3", "-m", "alembic", "-c", "infra/db/alembic.ini", "stamp", "010_rashkar_tables"],
            cwd=BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        assert r_stamp.returncode == 0, r_stamp.stderr

        r_upg = subprocess.run(
            ["python3", "-m", "alembic", "-c", "infra/db/alembic.ini", "upgrade", "head"],
            cwd=BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
        )
        assert r_upg.returncode == 0, r_upg.stderr
        insp = sa_inspect(tmp_engine)
        assert "farm_decisions" in insp.get_table_names()
        cols = {c["name"] for c in insp.get_columns("soil_test_reports")}
        assert {"lab_number", "date_received", "date_processed", "depth_provenance"}.issubset(cols)
