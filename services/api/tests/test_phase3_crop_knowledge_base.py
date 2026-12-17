"""Phase 3 Unified Agronomic Crop Knowledge Base regression & governance tests."""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user, require_admin
from cropnet.services.api.app.main import app
from cropnet.services.api.app.models.crop_knowledge_base import (
    CropKnowledgeAuditModel,
    CropKnowledgeFactModel,
)
from cropnet.services.api.app.models.soil_and_farm import Base
from cropnet.services.api.app.services.crop_knowledge.canonical_registry import (
    CANONICAL_CROP_BY_CODE,
    MAHARASHTRA_CANONICAL_CROPS,
    resolve_canonical_crop_id,
)
from cropnet.services.api.app.services.crop_knowledge.unified_service import (
    KnowledgeGovernanceError,
    compute_crop_knowledge_coverage,
    create_crop_cycle,
    create_crop_variety,
    create_knowledge_fact,
    create_rotation_intercropping,
    ensure_unified_catalogue_seeded,
    get_operational_crop_profile,
    migrate_legacy_seed_rules,
    resolve_knowledge_conflict,
    review_knowledge_fact,
    review_rotation_intercropping,
    review_variety,
)


@pytest.fixture()
def isolated_db():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "phase3_test.db"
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


def _make_client(db_session, *, user_id: str, is_admin: bool):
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


# ── 1. Canonical Crop Catalogue, Immutable IDs, Legacy Unification & Coverage ──


def test_canonical_catalogue_categories_aliases_and_duplicate_prevention(isolated_db):
    assert len(MAHARASHTRA_CANONICAL_CROPS) == 52
    categories = {c.category for c in MAHARASHTRA_CANONICAL_CROPS}
    assert {
        "Cereals & Millets",
        "Pulses",
        "Oilseeds",
        "Cash Crops",
        "Vegetables",
        "Fruits",
        "Spices & Plantation",
    }.issubset(categories)

    # Required crops present under immutable canonical IDs
    required_codes = {
        "rice", "wheat", "sorghum", "bajra", "maize", "finger_millet",
        "pigeon_pea", "chickpea", "green_gram", "black_gram",
        "soybean", "groundnut", "sunflower", "safflower", "sesame",
        "cotton", "sugarcane",
        "onion", "tomato", "brinjal", "chilli",
        "grapes", "pomegranate", "banana", "mango", "nagpur_orange", "sweet_lime", "guava", "papaya", "cashew",
    }
    assert required_codes.issubset(set(CANONICAL_CROP_BY_CODE.keys()))

    # Legacy IDs & multilingual names unify cleanly without deleting historical names
    assert resolve_canonical_crop_id("jowar") == "sorghum"
    assert resolve_canonical_crop_id("gram") == "chickpea"
    assert resolve_canonical_crop_id("tur") == "pigeon_pea"
    assert resolve_canonical_crop_id("moong") == "green_gram"
    assert resolve_canonical_crop_id("urad") == "black_gram"
    assert resolve_canonical_crop_id("ragi") == "finger_millet"
    assert resolve_canonical_crop_id("ज्वारी") == "sorghum"
    assert resolve_canonical_crop_id("हरभरा") == "chickpea"
    assert resolve_canonical_crop_id("चना") == "chickpea"

    # Distinct crops remain separate & aggregate terms never auto-merge
    assert resolve_canonical_crop_id("nagpur_orange") != resolve_canonical_crop_id("sweet_lime")
    assert resolve_canonical_crop_id("Other Kharif pulses") is None
    assert resolve_canonical_crop_id("citrus") is None

    # Idempotent catalogue seeding (no duplicates)
    c1 = ensure_unified_catalogue_seeded(isolated_db)
    c2 = ensure_unified_catalogue_seeded(isolated_db)
    assert c1 == 52
    assert c2 == 0


# ── 2. Evidence Tier Governance, Non-Extrapolation, Staleness & Insufficient Evidence ──


def test_evidence_tier_enforcement_non_extrapolation_and_staleness(isolated_db):
    admin_id = str(uuid.uuid4())
    # Catalogue identity exists without agronomic facts -> insufficient_evidence
    empty_profile = get_operational_crop_profile(isolated_db, "cashew")
    assert empty_profile["canonical_crop_code"] == "cashew"
    assert empty_profile["knowledge_status"] == "insufficient_evidence"
    assert empty_profile["operational_facts"] == []

    # Tier 2 / Tier 3 / legacy_unverified cannot authorize hard constraints
    for bad_tier in ("tier_2", "tier_3", "legacy_unverified"):
        with pytest.raises(KnowledgeGovernanceError, match="only 'tier_1' sources"):
            create_knowledge_fact(
                isolated_db,
                crop_ref="soybean",
                dimension="soil",
                parameter_key="ph_min",
                value_raw="5.5",
                evidence_tier=bad_tier,
                is_hard_constraint=True,
                actor_id=admin_id,
            )

    # Create district-specific approved Tier 1 fact -> NEVER extrapolated statewide!
    fact_dist, _ = create_knowledge_fact(
        isolated_db,
        crop_ref="jowar",  # resolves via legacy alias to sorghum
        dimension="seed_rate",
        parameter_key="seed_rate_rainfed",
        value_raw="10 kg/ha",
        unit_raw="kg/ha",
        source_id="mpkv_research_2023",
        page_or_table_ref="MPKV PoP p. 22",
        supporting_passage="For rainfed Rabi Jowar in Solapur district, use 10 kg/ha seed rate.",
        geographic_scope="district",
        agro_climatic_zone_code="SC",
        district_name="Solapur",
        season_code="rabi",
        evidence_tier="tier_1",
        is_hard_constraint=True,
        actor_id=admin_id,
    )
    assert fact_dist.canonical_crop_code == "sorghum"
    # Before approval, operational profile MUST remain insufficient_evidence
    assert get_operational_crop_profile(isolated_db, "sorghum", district_name="Solapur")["knowledge_status"] == "insufficient_evidence"

    review_knowledge_fact(
        isolated_db,
        fact_id=fact_dist.id,
        target_status="approved",
        reviewer_id=admin_id,
        comment="Verified MPKV Solapur guideline.",
    )

    # Statewide query must NOT treat Solapur fact as statewide
    state_prof = get_operational_crop_profile(isolated_db, "sorghum")
    assert state_prof["knowledge_status"] == "regional_only_not_statewide"
    assert state_prof["operational_facts"] == []
    assert len(state_prof["regional_specific_facts"]) == 1

    # Solapur query gets the approved fact
    sol_prof = get_operational_crop_profile(isolated_db, "sorghum", zone_code="SC", district_name="Solapur")
    assert sol_prof["knowledge_status"] == "approved_evidence_available"
    assert len(sol_prof["operational_facts"]) == 1

    # Stale approved fact (valid_to in the past) is isolated into stale_records
    stale_fact, _ = create_knowledge_fact(
        isolated_db,
        crop_ref="sorghum",
        dimension="climate",
        parameter_key="historical_rain_norm",
        value_raw="600 mm",
        unit_raw="mm",
        geographic_scope="state",
        valid_to=date.today() - timedelta(days=30),
        evidence_tier="tier_2",
        actor_id=admin_id,
    )
    review_knowledge_fact(isolated_db, fact_id=stale_fact.id, target_status="approved", reviewer_id=admin_id)
    prof_after_stale = get_operational_crop_profile(isolated_db, "sorghum", zone_code="SC", district_name="Solapur")
    assert len(prof_after_stale["stale_records"]) == 1
    assert all(f["id"] != stale_fact.id for f in prof_after_stale["operational_facts"])


# ── 3. Source Conflict Detection, Resolution & Tier 3 vs Tier 1 Protection ──


def test_source_conflict_detection_and_authorized_resolution(isolated_db):
    admin_id = str(uuid.uuid4())
    f1, c1 = create_knowledge_fact(
        isolated_db,
        crop_ref="chickpea",
        dimension="spacing",
        parameter_key="row_spacing_cm",
        value_raw="30 cm",
        unit_raw="cm",
        source_id="mpkv_research_2023",
        geographic_scope="agro_climatic_zone",
        agro_climatic_zone_code="SC",
        season_code="rabi",
        evidence_tier="tier_1",
        actor_id=admin_id,
    )
    assert c1 == []
    review_knowledge_fact(isolated_db, fact_id=f1.id, target_status="approved", reviewer_id=admin_id)

    # Disagreeing value from second source creates unresolved conflict without averaging or overwriting
    f2, c2 = create_knowledge_fact(
        isolated_db,
        crop_ref="gram",
        dimension="spacing",
        parameter_key="row_spacing_cm",
        value_raw="45 cm",
        unit_raw="cm",
        source_id="public_blog_tier3",
        geographic_scope="agro_climatic_zone",
        agro_climatic_zone_code="SC",
        season_code="rabi",
        evidence_tier="tier_3",
        actor_id=admin_id,
    )
    assert len(c2) == 1
    conflict = c2[0]
    assert conflict.status == "unresolved"
    assert conflict.value_a == "30 cm"
    assert conflict.value_b == "45 cm"

    # Direct approval blocked while unresolved conflict exists
    with pytest.raises(KnowledgeGovernanceError, match="unresolved source conflict"):
        review_knowledge_fact(isolated_db, fact_id=f2.id, target_status="approved", reviewer_id=admin_id)

    # Tier 3 cannot be chosen over Tier 1
    with pytest.raises(KnowledgeGovernanceError, match="Tier 3 source cannot be selected over Tier 1"):
        resolve_knowledge_conflict(
            isolated_db,
            conflict_id=conflict.id,
            selected_fact_id=f2.id,
            reviewer_id=admin_id,
        )

    # Reviewer selects Tier 1 fact -> resolves conflict & rejects Tier 3
    resolved = resolve_knowledge_conflict(
        isolated_db,
        conflict_id=conflict.id,
        selected_fact_id=f1.id,
        reviewer_id=admin_id,
        resolution_notes="Confirmed MPKV Tier 1 spacing.",
    )
    assert resolved.status == "resolved"
    assert resolved.selected_fact_id == f1.id
    isolated_db.refresh(f2)
    assert f2.review_status == "rejected"


# ── 4. Perennial Cycles, Varieties, Rotations, Legacy Migration & Coverage API ──


def test_perennial_cycles_varieties_rotations_legacy_migration_and_api(isolated_db):
    admin_id = str(uuid.uuid4())
    farmer_id = str(uuid.uuid4())

    # Perennial crop cannot be forced into annual_seasonal cycle
    with pytest.raises(KnowledgeGovernanceError, match="perennial_horticultural"):
        create_crop_cycle(
            isolated_db,
            crop_ref="pomegranate",
            cycle_type="annual_seasonal",
            cycle_code="kharif",
            cycle_label="Kharif Annual",
        )

    cycle = create_crop_cycle(
        isolated_db,
        crop_ref="pomegranate",
        cycle_type="perennial_horticultural",
        cycle_code="mrig_bahar",
        cycle_label="Mrig Bahar (June-July Flowering)",
        agro_climatic_zone_code="SC",
        sowing_or_pruning_window="June - July Bahar regulation",
        harvest_window="December - February",
        source_id="icar_nrcp_manage_2022",
        evidence_tier="tier_1",
        approve_immediately=True,
        reviewer_id=admin_id,
    )
    assert cycle.cycle_code == "mrig_bahar"

    # Variety registry: pending variety excluded until approved, supplier_availability_claimed=False
    v = create_crop_variety(
        isolated_db,
        crop_ref="soybean",
        variety_code="MAUS-158",
        variety_name="MAUS-158 (Parbhani)",
        releasing_institution="VNMKV Parbhani",
        source_id="vnmkv_pop_test",
        agro_climatic_zone_code="AR",
        season_code="kharif",
        duration_days_min=93,
        duration_days_max=98,
        page_or_table_ref="Table 2, p. 14",
        evidence_tier="tier_1",
        actor_id=admin_id,
    )
    assert v.supplier_availability_claimed is False
    assert get_operational_crop_profile(isolated_db, "soybean", zone_code="AR")["approved_varieties"] == []
    review_variety(isolated_db, variety_id=v.id, target_status="approved", reviewer_id=admin_id)
    assert len(get_operational_crop_profile(isolated_db, "soybean", zone_code="AR")["approved_varieties"]) == 1

    # Rotation & intercropping: pending excluded until approved
    rot = create_rotation_intercropping(
        isolated_db,
        relationship_type="intercropping",
        primary_crop_ref="pigeon_pea",
        companion_or_previous_crop_ref="soybean",
        compatibility_status="scientifically_supported",
        nutrient_interaction="Biological nitrogen fixation & complementary root depth",
        pest_disease_carryover="Reduces continuous monocrop pod borer build-up",
        agro_climatic_zone_code="AR",
        season_code="kharif",
        source_id="vnmkv_pop_test",
        evidence_tier="tier_1",
        actor_id=admin_id,
    )
    assert get_operational_crop_profile(isolated_db, "tur", zone_code="AR")["approved_rotations_intercropping"] == []
    review_rotation_intercropping(isolated_db, rotation_id=rot.id, target_status="approved", reviewer_id=admin_id)
    assert len(get_operational_crop_profile(isolated_db, "tur", zone_code="AR")["approved_rotations_intercropping"]) == 1

    # Legacy migration keeps unverified rules non-operative (pending_review / legacy_unverified)
    mig = migrate_legacy_seed_rules(isolated_db, actor_id=admin_id)
    assert mig["migrated_approved_tier1"] >= 1
    assert mig["migrated_pending_review"] >= 1
    assert (
        isolated_db.query(CropKnowledgeFactModel)
        .filter(
            CropKnowledgeFactModel.evidence_tier == "legacy_unverified",
            CropKnowledgeFactModel.review_status == "approved",
        )
        .count()
        == 0
    )

    # API access control + existing crop & heat-risk compatibility
    try:
        farmer_client = _make_client(isolated_db, user_id=farmer_id, is_admin=False)
        cat_resp = farmer_client.get("/api/v1/crop-knowledge/catalogue")
        assert cat_resp.status_code == 200
        assert len(cat_resp.json()) == 52

        cov_resp = farmer_client.get("/api/v1/crop-knowledge/coverage")
        assert cov_resp.status_code == 200
        cov = cov_resp.json()
        assert cov["total_canonical_crops"] == 52
        assert cov["crops_identity_only_insufficient_evidence"] > 0

        # Non-admin rejected on admin review/submit endpoints -> 403
        forbid = farmer_client.post(
            "/api/v1/crop-knowledge/facts",
            json={
                "crop_ref": "cotton",
                "dimension": "soil",
                "parameter_key": "ph",
                "value_raw": "6.5",
            },
        )
        assert forbid.status_code == 403

        # Existing /api/v1/crops/{id} resolves legacy alias 'jowar' -> sorghum profile
        legacy_crop_resp = farmer_client.get("/api/v1/crops/jowar")
        assert legacy_crop_resp.status_code == 200
        assert legacy_crop_resp.json()["id"] == "sorghum"

        # Existing /api/v1/heat-risk/crop accepts BOTH canonical 'sorghum' and legacy 'jowar'
        hr_canon = farmer_client.post(
            "/api/v1/heat-risk/crop",
            json={"crop_code": "sorghum", "forecast_tmax_c": 39.0, "forecast_tmin_c": 22.0},
        )
        assert hr_canon.status_code == 200
        assert hr_canon.json()["crop_code"] == "sorghum"

        hr_legacy = farmer_client.post(
            "/api/v1/heat-risk/crop",
            json={"crop_code": "jowar", "forecast_tmax_c": 39.0, "forecast_tmin_c": 22.0},
        )
        assert hr_legacy.status_code == 200
        assert hr_legacy.json()["crop_code"] == "sorghum"
    finally:
        app.dependency_overrides.clear()


# ── 5. Alembic Migration 013 -> 014 Chain Compatibility ──


def test_alembic_migration_014_creates_phase3_tables():
    cropnet_root = Path(__file__).resolve().parents[3]
    alembic_ini = cropnet_root / "infra" / "db" / "alembic.ini"
    scripts_loc = cropnet_root / "infra" / "db" / "migrations"

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "mig014.db"
        db_url = f"sqlite:///{db_file}"
        cfg = Config(str(alembic_ini))
        cfg.set_main_option("script_location", str(scripts_loc))
        cfg.set_main_option("sqlalchemy.url", db_url)

        prev = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = db_url
        try:
            command.stamp(cfg, "012_phase1_geospatial_foundation")
            command.upgrade(cfg, "014_phase3_unified_crop_knowledge_base")

            eng = create_engine(db_url)
            with eng.connect() as conn:
                tables = {
                    r[0]
                    for r in conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    ).fetchall()
                }
                assert {
                    "crop_knowledge_facts",
                    "crop_knowledge_audit",
                    "crop_knowledge_conflicts",
                    "crop_knowledge_cycles",
                    "crop_varieties",
                    "crop_rotation_intercropping",
                }.issubset(tables)
                cols = {c[1] for c in conn.execute(text("PRAGMA table_info(agri_canonical_crops)")).fetchall()}
                assert "cycle_type" in cols
            eng.dispose()
        finally:
            if prev is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev
