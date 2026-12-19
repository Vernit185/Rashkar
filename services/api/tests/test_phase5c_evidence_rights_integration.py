"""Phase 5C Evidence Rights Verification & Current Institutional Sources regression tests."""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user, require_admin
from cropnet.services.api.app.main import app
import cropnet.services.api.app.models  # noqa: F401
from cropnet.services.api.app.models.crop_knowledge_base import CropKnowledgeFactModel
from cropnet.services.api.app.models.data_foundation import (
    RIGHTS_STATUS_VALUES,
    DataSourceRegistryModel,
    DatasetVersionModel,
    SourceRightsAuditModel,
)
from cropnet.services.api.app.models.soil_and_farm import Base
from cropnet.services.api.app.schemas.recommendations import (
    AdministrativeContextInput,
    ClimateContextInput,
    IrrigationWaterContextInput,
    LaboratorySoilObservations,
    ObservationOrigin,
    SoilObservationBundle,
    SuitabilityState,
    TypedAnalysisInput,
)
from cropnet.services.api.app.services.evidence_activation import (
    PHASE5C_CURRENT_SOURCE_KEYS,
    EvidenceActivationError,
    check_source_rights_eligibility,
    compute_activation_readiness,
    discover_icar_crida_ccp_portal,
    ingest_official_source_bytes,
    ingest_official_source_url,
    list_activation_candidates,
    list_source_rights_audit,
    review_activation_candidate,
    seed_official_evidence_sources,
    validate_allowlisted_url,
    verify_source_rights,
)
from cropnet.services.api.app.services.recommendations.engine import evaluate_crop_recommendations


def _new_session():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    return sessionmaker(bind=eng)(), eng


def _build_minimal_pdf(page_texts: list[str]) -> bytes:
    objects: list[bytes] = []
    page_ids: list[int] = []
    content_ids: list[int] = []
    next_id = 4
    for _ in page_texts:
        page_ids.append(next_id)
        content_ids.append(next_id + 1)
        next_id += 2
    kids = " ".join(f"{p} 0 R" for p in page_ids).encode("ascii")
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(b"2 0 obj\n<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode("ascii") + b" >>\nendobj\n")
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for pid, cid, txt in zip(page_ids, content_ids, page_texts):
        safe = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT\n/F1 11 Tf\n40 720 Td\n({safe}) Tj\nET\n".encode("latin-1", errors="ignore")
        objects.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> /MediaBox [0 0 612 792] /Contents {cid} 0 R >>\nendobj\n".encode("ascii")
        )
        objects.append(
            f"{cid} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream\nendobj\n"
        )
    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for o in objects:
        offsets.append(len(buf))
        buf.extend(o)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def test_rights_lifecycle_states_evidence_requirement_expiry_and_commercial_gate():
    db, eng = _new_session()
    try:
        seed_official_evidence_sources(db)
        assert set(RIGHTS_STATUS_VALUES) == {
            "unverified",
            "permission_pending",
            "permission_granted",
            "restricted_noncommercial",
            "permission_denied",
            "expired",
            "superseded",
        }

        # Cannot grant rights to PDKV without licence_url / written permission evidence
        with pytest.raises(EvidenceActivationError, match="requires explicit licence_url"):
            verify_source_rights(
                db,
                source_key="pdkv_cotton_research_recommendations",
                rights_status="permission_granted",
                reviewer_id="admin-1",
                reason="Site is public university domain",
            )

        # Grant PDKV written authorization cleanly -> audited and preserved
        res = verify_source_rights(
            db,
            source_key="pdkv_cotton_research_recommendations",
            rights_status="permission_granted",
            reviewer_id="admin-1",
            reviewer_email="admin@cropnet.test",
            reason="Written MOU Letter No. PDKV/RES/2026-44 verified",
            permission_evidence="Signed MOU dated 2026-12-01 authorizing advisory use",
            commercial_use_allowed=True,
            rights_expiry_date=date(2027, 12, 31),
        )
        assert res["rights_status"] == "permission_granted"
        assert len(list_source_rights_audit(db, source_key="pdkv_cotton_research_recommendations")) == 1

        # Test runtime Phase 4 gate when approved source rights expire or become denied (without altering KB fact!)
        src = db.query(DataSourceRegistryModel).filter_by(source_key="pdkv_cotton_research_recommendations").first()
        src.rights_expiry_date = date.today() - timedelta(days=1)
        db.commit()
        elig_ok, elig_msg = check_source_rights_eligibility(src)
        assert elig_ok is False
        assert "expired" in elig_msg.lower()

        # Seed complete Phase 3 facts under that source and prove expired rights withhold recommendations
        for dim, pkey, val, sjson in (
            ("season_sowing", "sowing_window", "Kharif", {"allowed_seasons": ["kharif"]}),
            ("soil", "soil_conditions", "medium black pH 6.5 - 7.8", None),
            ("climate", "climate_requirement", "700 - 1000 mm rainfall", None),
        ):
            db.add(
                CropKnowledgeFactModel(
                    id=str(uuid.uuid4()),
                    canonical_crop_code="cotton",
                    dimension=dim,
                    parameter_key=pkey,
                    value_raw=val,
                    value_normalized=val,
                    structured_value_json=sjson,
                    source_id="pdkv_cotton_research_recommendations",
                    geographic_scope="district",
                    district_name="Akola",
                    season_code="kharif",
                    temporal_status="current",
                    evidence_tier="tier_1",
                    review_status="approved",
                )
            )
        db.commit()

        analysis_input = TypedAnalysisInput(
            owner_id="u-1",
            farm_id="farm-rights-expiry",
            analysis_date=date.today(),
            manual_season_code="kharif",
            administrative_context=AdministrativeContextInput(
                state="Maharashtra",
                district="Akola",
                coverage_status="verified_exact",
                is_spatial_verified=True,
            ),
            soil_observations=SoilObservationBundle(
                laboratory=LaboratorySoilObservations(origin=ObservationOrigin.LABORATORY_MEASURED, soil_ph=7.0)
            ),
            climate_context=ClimateContextInput(
                origin=ObservationOrigin.MAPPED_OBSERVATION,
                is_available=True,
                annual_rainfall_mm=800.0,
            ),
            irrigation_water=IrrigationWaterContextInput(
                availability_origin=ObservationOrigin.FARMER_REPORTED,
                irrigation_available=True,
                reliability="reliable",
            ),
            target_crops=["cotton"],
        )
        run_expired = evaluate_crop_recommendations(db, analysis_input=analysis_input, owner_id="u-1")
        assert run_expired.ranked_recommendations == []
        # Stored approved fact MUST remain preserved intact!
        assert db.query(CropKnowledgeFactModel).filter_by(source_id="pdkv_cotton_research_recommendations", review_status="approved").count() == 3

        # Restore future expiry and verify commercial mode block on restricted_noncommercial
        src.rights_expiry_date = date.today() + timedelta(days=30)
        db.commit()
        run_valid = evaluate_crop_recommendations(db, analysis_input=analysis_input, owner_id="u-1")
        assert [c.canonical_crop_code for c in run_valid.ranked_recommendations] == ["cotton"]

        icar_src = db.query(DataSourceRegistryModel).filter_by(source_key="icar_kharif_agro_advisories_2025").first()
        ok_nc, _ = check_source_rights_eligibility(icar_src, deployment_usage_mode="non_commercial_advisory")
        ok_comm, msg_comm = check_source_rights_eligibility(icar_src, deployment_usage_mode="commercial")
        assert ok_nc is True
        assert ok_comm is False
        assert "commercial" in msg_comm.lower()
    finally:
        db.close()
        eng.dispose()


def test_icrisat_2026_licence_conflict_ai_tier_historical_status_and_third_party_isolation():
    db, eng = _new_session()
    try:
        seed_official_evidence_sources(db)
        src = db.query(DataSourceRegistryModel).filter_by(source_key="icrisat_maharashtra_anticipatory_plan_2026").first()
        assert src is not None
        assert src.rights_status == "restricted_noncommercial"
        assert src.rights_conflict_flag is True
        assert "agris.fao.org" in (src.rights_conflict_notes or "")
        assert "oar.icrisat.org/13644/" in (src.rights_conflict_notes or "")
        # Cannot promote into operational Phase 3 while unresolved conflict remains
        ok_before, msg_before = check_source_rights_eligibility(src)
        assert ok_before is False
        assert "conflict" in msg_before.lower()

        # Ingest PDF for internal review (permitted by PDF Page 2 non-commercial sharing grant)
        icrisat_pdf = _build_minimal_pdf([
            "© International Crops Research Institute for the Semi-Arid Tropics (ICRISAT), 2026. All rights reserved. Shared for non-commercial purposes.",
            "Executive summary: Kharif 2026 Maharashtra below-normal rainfall under El Nino; Cotton, Maize and Soybean are vulnerable; Bajra, Jowar and Ragi show drought resilience. Source: IMD / IITM forecast Table 5.",
        ])
        ing = ingest_official_source_bytes(
            db,
            source_key="icrisat_maharashtra_anticipatory_plan_2026",
            raw_bytes=icrisat_pdf,
            filename="Anticipatory_Action_Maharashtra_2026.pdf",
            mime_type="application/pdf",
        )
        assert ing["candidates_extracted"] >= 1

        cands = list_activation_candidates(db, source_key="icrisat_maharashtra_anticipatory_plan_2026")
        assert len(cands) >= 1
        for c in cands:
            assert c["evidence_tier"] == "tier_2"
            assert c["temporal_status"] == "archived_seasonal"
            assert c["evidence_category"] == "contingency_plan"
            assert "80%" in (c["ai_generated_fraction_note"] or "")
            assert c["operationally_eligible"] is False

        # Third-party material detection flagged on Table/IMD passage
        assert any(c["contains_third_party_material"] for c in cands)
        # Attempting approval MUST fail due to unresolved OAR/AGRIS conflict
        with pytest.raises(EvidenceActivationError, match="conflict"):
            review_activation_candidate(
                db,
                candidate_id=cands[0]["id"],
                action="approve",
                reviewer_id="admin-1",
                reviewer_email="admin@cropnet.test",
                reason="Test conflict gate",
                evidence_tier="tier_2",
            )

        # Even if admin verifies ICRISAT non-commercial rights and resolves conflict, Tier 2 hard-constraint & contingency isolation hold
        verify_source_rights(
            db,
            source_key="icrisat_maharashtra_anticipatory_plan_2026",
            rights_status="restricted_noncommercial",
            reviewer_id="admin-1",
            reason="Confirmed non-commercial attribution from PDF p.2; commercial use disallowed pending info.comms@icrisat.org clarification",
            commercial_use_allowed=False,
            resolve_conflict=True,
        )
        with pytest.raises(EvidenceActivationError, match="Tier 1"):
            review_activation_candidate(
                db,
                candidate_id=cands[0]["id"],
                action="approve",
                reviewer_id="admin-1",
                reviewer_email="admin@cropnet.test",
                reason="Cannot allow Tier 2 hard exclusion",
                evidence_tier="tier_2",
                is_hard_constraint=True,
            )
    finally:
        db.close()
        eng.dispose()


def test_icar_crida_current_ccp_portal_strict_tls_and_district_discovery():
    db, eng = _new_session()
    try:
        seed_official_evidence_sources(db)
        validate_allowlisted_url("https://icar-crida.res.in/ccp.html")

        # Strict TLS ConnectError tracked without bypassing verify=True
        def tls_fail_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired")

        with pytest.raises(Exception, match="CERTIFICATE_VERIFY_FAILED"):
            ingest_official_source_url(
                db,
                source_key="icar_crida_ccp_portal",
                transport=httpx.MockTransport(tls_fail_handler),
            )
        ccp_src = db.query(DataSourceRegistryModel).filter_by(source_key="icar_crida_ccp_portal").first()
        assert ccp_src.ingestion_status == "tls_verification_failed"
        assert ccp_src.access_status == "unavailable"

        # Portal parser extracts documented Maharashtra / Vidarbha links & endpoints cleanly
        sample_ccp_html = """
        <html><body>
          <p>Copyright © ICAR-CRIDA, Hyderabad. For contingency planning only.</p>
          <select id="district">
            <option value="Nagpur">Nagpur</option>
          </select>
          <a href="/CP/Maharastra/PDKV%2C%20Akola/Nagpur.pdf">Nagpur District Contingency Plan</a>
          <a href="/CP/Maharastra/PDKV%2C%20Akola/Buldana.pdf">Buldana District Contingency Plan</a>
          <script>const url = "/api/crida_districts.json";</script>
        </body></html>
        """
        disc = discover_icar_crida_ccp_portal(sample_ccp_html)
        assert disc["vidarbha_links_count"] == 2
        assert {i["district"] for i in disc["maharashtra_links"]} == {"Nagpur", "Buldana"}
        assert "https://icar-crida.res.in/api/crida_districts.json" in disc["documented_endpoints"]
        assert "Copyright" in (disc["copyright_notice"] or "")
    finally:
        db.close()
        eng.dispose()


def test_alembic_018_six_stage_readiness_and_admin_rights_endpoints():
    tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_db.close()
    prev_db = os.environ.get("DATABASE_URL")
    prev_sync = os.environ.get("SYNC_DATABASE_URL")
    try:
        db_url = f"sqlite:///{tmp_db.name}"
        os.environ["DATABASE_URL"] = db_url
        os.environ["SYNC_DATABASE_URL"] = db_url

        repo_root = Path(__file__).resolve().parents[3]
        eng = create_engine(db_url, connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=eng)
        cfg = Config(str(repo_root / "infra" / "db" / "alembic.ini"))
        cfg.set_main_option("script_location", str(repo_root / "infra" / "db" / "migrations"))
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.stamp(cfg, "018_phase5c_evidence_rights_and_sources")
        command.downgrade(cfg, "017_phase5b_vidarbha_evidence_batch1")
        command.upgrade(cfg, "head")

        with eng.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "018_phase5c_evidence_rights_and_sources"
            src_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(agri_data_sources)")).fetchall()}
            assert {"rights_status", "rights_holder", "permission_evidence_uri", "rights_expiry_date", "rights_conflict_flag"}.issubset(src_cols)
            ver_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(agri_dataset_versions)")).fetchall()}
            assert {"rights_status", "licence_url", "rights_expiry_date"}.issubset(ver_cols)

        SessionLocal = sessionmaker(bind=eng)
        db = SessionLocal()

        def _override_db():
            try:
                yield db
            finally:
                pass

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[require_admin] = lambda: CurrentUser(
            user_id=uuid.uuid4(),
            email="admin@cropnet.test",
            is_admin=True,
        )

        with TestClient(app) as client:
            # 1. Verify permission upload endpoint on PDKV source (preserving existing extracted docs)
            up = client.post(
                "/api/v1/evidence-activation/sources/pdkv_joint_agresco_2025_en/permission-evidence/upload",
                files={"file": ("pdkv_auth.pdf", b"%PDF-1.4\nSigned PDKV Permission\n", "application/pdf")},
                data={
                    "reason": "Uploaded official signed PDKV permission letter",
                    "rights_status": "permission_granted",
                    "rights_holder": "Dr. PDKV Akola",
                    "commercial_use_allowed": "true",
                },
            )
            assert up.status_code == 201, up.text
            assert up.json()["rights_status"] == "permission_granted"

            # 2. Readiness MUST distinguish ingested vs reviewed vs operationally approved cleanly
            r_ready = client.get("/api/v1/evidence-activation/readiness")
            assert r_ready.status_code == 200
            ready_data = r_ready.json()
            assert "source_readiness_matrix" in ready_data
            pdkv_row = next(x for x in ready_data["source_readiness_matrix"] if x["source_key"] == "pdkv_joint_agresco_2025_en")
            assert pdkv_row["rights_verified"] is True
            assert pdkv_row["operationally_approved"] is False

            # 3. Audit trail persisted
            r_aud = client.get("/api/v1/evidence-activation/sources/rights-audit?source_key=pdkv_joint_agresco_2025_en")
            assert r_aud.status_code == 200
            assert len(r_aud.json()) == 1

            # 4. Non-admin forbidden from modifying rights
            app.dependency_overrides.clear()
            app.dependency_overrides[get_db] = _override_db
            app.dependency_overrides[get_current_user] = lambda: CurrentUser(
                user_id=uuid.uuid4(),
                email="farmer@cropnet.test",
                is_admin=False,
            )
            r_denied = client.post(
                "/api/v1/evidence-activation/sources/pdkv_cotton_research_recommendations/rights",
                json={"rights_status": "permission_granted", "reason": "Unauthorized attempt", "licence_url": "https://pdkv.ac.in"},
            )
            assert r_denied.status_code == 403

        db.close()
        eng.dispose()
    finally:
        app.dependency_overrides.clear()
        if prev_db is not None:
            os.environ["DATABASE_URL"] = prev_db
        else:
            os.environ.pop("DATABASE_URL", None)
        if prev_sync is not None:
            os.environ["SYNC_DATABASE_URL"] = prev_sync
        else:
            os.environ.pop("SYNC_DATABASE_URL", None)
        if os.path.exists(tmp_db.name):
            os.unlink(tmp_db.name)
