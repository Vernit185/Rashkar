"""Phase 5B Vidarbha Evidence Batch 1 regression tests."""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import date
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, require_admin
from cropnet.services.api.app.main import app
import cropnet.services.api.app.models  # noqa: F401
from cropnet.services.api.app.models.crop_knowledge_base import CropKnowledgeFactModel
from cropnet.services.api.app.models.data_foundation import (
    AgriculturalEvidenceCandidateModel,
    DataSourceRegistryModel,
    SourceDocumentModel,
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
    OFFICIAL_EVIDENCE_SOURCES,
    PDKV_SOURCE_ZONES,
    VIDARBHA_BATCH1_PRIORITY_CROPS,
    VIDARBHA_BATCH1_SOURCE_KEYS,
    EvidenceActivationError,
    compute_activation_readiness,
    discover_icar_crida_maharashtra_links,
    discover_pdkv_agresco_links,
    get_document_page_preview,
    ingest_official_source_bytes,
    ingest_official_source_url,
    list_activation_candidates,
    review_activation_candidate,
    run_vidarbha_evidence_batch,
    seed_official_evidence_sources,
    update_source_licence_status,
)
from cropnet.services.api.app.services.recommendations.engine import evaluate_crop_recommendations


def _build_minimal_pdf(page_texts: list[str]) -> bytes:
    """Create a minimal deterministic multi-page PDF with Helvetica text streams."""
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


def _new_session():
    eng = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    return sessionmaker(bind=eng)(), eng


def test_vidarbha_batch1_official_sources_registered_without_duplicating_yavatmal():
    db, eng = _new_session()
    try:
        seed_official_evidence_sources(db)
        rows = db.query(DataSourceRegistryModel).all()
        by_url = {r.source_url: r for r in rows}

        expected_urls = {
            "https://www.pdkv.ac.in/?page_id=124",
            "https://www.pdkv.ac.in/?page_id=4387",
            "https://www.pdkv.ac.in/?page_id=4508",
            "https://www.pdkv.ac.in/?page_id=4040",
            "https://www.pdkv.ac.in/?page_id=4051",
            "https://www.pdkv.ac.in/?page_id=4584",
            "https://www.pdkv.ac.in/Circulars/Recom-2024English.pdf",
            "https://www.pdkv.ac.in/Circulars/Recom-2024Marathi.pdf",
            "https://www.pdkv.ac.in/Circulars/Recom-2025English.pdf",
            "https://www.pdkv.ac.in/Circulars/Recom-2025Marathi.pdf",
            "https://www.pdkv.ac.in/Circulars/Recom-2026Marathi.pdf",
            "https://www.icar-crida.res.in/Crop_Contingency_Plan.html",
            "https://www.icar-crida.res.in/CP/Maharastra/PDKV%2C%20Akola/Nagpur.pdf",
            "https://www.icar-crida.res.in/CP/Maharastra/PDKV%2C%20Akola/Amravati.pdf",
        }
        assert expected_urls.issubset(set(by_url.keys()))
        # Ensure Yavatmal URL is not duplicated across Phase 5A and Phase 5B
        yavatmal_rows = db.query(DataSourceRegistryModel).filter(
            DataSourceRegistryModel.source_url == "https://www.pdkv.ac.in/?page_id=4040"
        ).all()
        assert len(yavatmal_rows) == 1
        assert yavatmal_rows[0].source_key == "pdkv_yavatmal_research_activities"
        # All newly added PDKV/CRIDA URLs start permission_pending until verified
        for k in VIDARBHA_BATCH1_SOURCE_KEYS:
            src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.source_key == k).first()
            assert src is not None
            assert src.licence_status == "permission_pending"
        assert set(VIDARBHA_BATCH1_PRIORITY_CROPS) == {"cotton", "soybean", "pigeon_pea", "sorghum", "chickpea", "rice"}
    finally:
        db.close()
        eng.dispose()


def test_pdkv_and_icar_crida_link_discovery_preserves_language_and_missing_english_2026():
    pdkv_html = """
    <html><body>
      <h2>Joint AGRESCO Recommendations</h2>
      <ul>
        <li><a href="https://www.pdkv.ac.in/Circulars/Recom-2026Marathi.pdf">Joint AGRESCO 2026 Marathi</a> (English unlinked)</li>
        <li><a href="https://www.pdkv.ac.in/Circulars/Recom-2025English.pdf">Joint AGRESCO 2025 English</a></li>
        <li><a href="https://www.pdkv.ac.in/Circulars/Recom-2025Marathi.pdf">Joint AGRESCO 2025 Marathi</a></li>
        <li><a href="https://external.example.com/spoof.pdf">Untrusted mirror</a></li>
      </ul>
    </body></html>
    """
    pdkv_res = discover_pdkv_agresco_links(pdkv_html)
    assert pdkv_res["joint_agresco_2026_marathi_linked"] is True
    assert pdkv_res["joint_agresco_2026_english_linked"] is False
    urls = {d["url"] for d in pdkv_res["discovered_pdfs"]}
    assert "https://www.pdkv.ac.in/Circulars/Recom-2026Marathi.pdf" in urls
    assert "https://www.pdkv.ac.in/Circulars/Recom-2025English.pdf" in urls
    assert "https://external.example.com/spoof.pdf" not in urls

    crida_html = """
    <html><body>
      <a href="/CP/Maharastra/PDKV%2C%20Akola/Nagpur.pdf">Nagpur</a>
      <a href="/CP/Maharastra/PDKV%2C%20Akola/Amravati.pdf">Amravati</a>
      <a href="/CP/Karnataka/Bengaluru.pdf">Bengaluru</a>
    </body></html>
    """
    crida_res = discover_icar_crida_maharashtra_links(crida_html)
    assert crida_res["discovered_plan_count"] == 2
    assert crida_res["vidarbha_plans_count"] == 2
    assert {p["district"] for p in crida_res["plans"]} == {"Nagpur", "Amravati"}


def test_pdkv_html_and_pdf_copyright_excerpt_only_marathi_english_and_pdkv_zones():
    db, eng = _new_session()
    try:
        seed_official_evidence_sources(db)

        html_cotton = b"""
        <html><body>
          <h1>AICRP on Cotton, PDKV Akola</h1>
          <p>Cotton variety AKH-081 recommended for medium to deep black soils under Assured Rainfall Kharif Crop Zone in Akola, Washim, Buldhana and Amravati districts (excluding Melghat hill taluka) during Kharif sowing window June 25 to July 15 at 60x30 cm spacing and seed rate 2.5 kg/ha.</p>
        </body></html>
        """
        res_en = ingest_official_source_bytes(
            db,
            source_key="pdkv_cotton_research_recommendations",
            raw_bytes=html_cotton,
            filename="cotton_4387.html",
            mime_type="text/html",
        )
        assert res_en["candidates_extracted"] >= 1
        assert res_en["licence_status"] == "permission_pending"

        # Copyrighted permission_pending material MUST NOT copy full body into disk artifact
        doc_en = db.query(SourceDocumentModel).filter(SourceDocumentModel.id == res_en["document_id"]).first()
        assert doc_en is not None
        assert doc_en.storage_uri == "memory_redacted_pending_permission"
        assert all(p.get("excerpt_only") is True and len(p.get("text", "")) <= 400 for p in doc_en.extracted_pages_json)

        # Check PDKV zone preservation & taluka exception + crop canonicalization
        en_cands = list_activation_candidates(db, source_key="pdkv_cotton_research_recommendations", language_code="en")
        assert len(en_cands) >= 1
        assert any(c["canonical_crop_code"] == "cotton" for c in en_cands)
        cotton_cand = next(c for c in en_cands if c["canonical_crop_code"] == "cotton")
        # PDKV zone MUST NOT be automatically equated to VRL..HRM
        assert cotton_cand["agro_climatic_zone_code"] is None
        assert cotton_cand["source_region_zone"] == "Assured Rainfall Kharif Crop Zone"
        assert "Melghat" in (cotton_cand["taluka_exceptions"] or "")
        assert set(cotton_cand["vidarbha_districts"] or []) >= {"Akola", "Washim", "Buldana", "Amravati"}

        # Marathi version stored separately with Marathi language_code="mr" and historical status for 2024
        pdf_mr = _build_minimal_pdf([
            "Soybean (JS-335) Kharif sowing June 15 to July 10 in Moderate Rainfall Zone, Wardha and Nagpur. Crop duration 95 days, fertilizer NPK 30:60:30 kg/ha.",
        ])
        res_mr = ingest_official_source_bytes(
            db,
            source_key="pdkv_joint_agresco_2025_mr",
            raw_bytes=pdf_mr,
            filename="Recom-2025Marathi.pdf",
            mime_type="application/pdf",
        )
        assert res_mr["candidates_extracted"] >= 1
        mr_cands = list_activation_candidates(db, source_key="pdkv_joint_agresco_2025_mr", language_code="mr")
        assert len(mr_cands) >= 1
        assert all(c["language_code"] == "mr" for c in mr_cands)
        assert all(c["review_status"] == "pending_review" for c in mr_cands)

        # Attempting to approve permission_pending candidate MUST be blocked by Phase 5A licence gate
        with pytest.raises(EvidenceActivationError, match="permission_pending"):
            review_activation_candidate(
                db,
                candidate_id=cotton_cand["id"],
                action="approve",
                reviewer_id="admin-1",
                reviewer_email="admin@cropnet.test",
                reason="Attempting bypass check",
                evidence_tier="tier_1",
            )
    finally:
        db.close()
        eng.dispose()


def test_icar_crida_contingency_isolated_from_phase3_and_phase4_baseline_recommendations():
    db, eng = _new_session()
    try:
        seed_official_evidence_sources(db)
        # Verify Nagpur contingency source under non-commercial licence ONLY to test contingency isolation even AFTER approval
        update_source_licence_status(
            db,
            source_key="icar_crida_nagpur_contingency_plan",
            licence_status="non_commercial_restricted",
            permitted_usage="non_commercial_advisory",
            reviewer_id="admin-1",
            reason="Verified non-commercial institutional testing",
        )
        contingency_pdf = _build_minimal_pdf([
            "Contingency plan for Nagpur district: under delayed monsoon by 4 weeks in shallow soil, sow Soybean + Pigeonpea intercropping (4:2 row ratio) as drought mitigation contingency measure.",
        ])
        res = ingest_official_source_bytes(
            db,
            source_key="icar_crida_nagpur_contingency_plan",
            raw_bytes=contingency_pdf,
            filename="Nagpur.pdf",
            mime_type="application/pdf",
        )
        assert res["candidates_extracted"] >= 1
        cont_cands = list_activation_candidates(
            db,
            source_key="icar_crida_nagpur_contingency_plan",
            evidence_category="contingency_plan",
        )
        assert len(cont_cands) >= 1
        assert all(c["evidence_category"] == "contingency_plan" for c in cont_cands)

        # Even when an admin explicitly approves a contingency candidate, it MUST NOT promote into CropKnowledgeFactModel
        rev = review_activation_candidate(
            db,
            candidate_id=cont_cands[0]["id"],
            action="approve",
            reviewer_id="admin-1",
            reviewer_email="admin@cropnet.test",
            reason="Approve contingency advisory in isolated queue",
            evidence_tier="tier_1",
        )
        assert rev["contingency_isolated"] is True
        assert rev["promoted_fact_id"] is None
        assert db.query(CropKnowledgeFactModel).count() == 0

        # Run Phase 4 deterministic recommendation engine for Nagpur Soybean: MUST remain INSUFFICIENT_EVIDENCE
        analysis_input = TypedAnalysisInput(
            owner_id="farmer-nagpur-1",
            farm_id="farm-nagpur-contingency-test",
            analysis_date=date(2026, 7, 1),
            manual_season_code="kharif",
            administrative_context=AdministrativeContextInput(
                state="Maharashtra",
                district="Nagpur",
                coverage_status="verified_exact",
                is_spatial_verified=True,
            ),
            soil_observations=SoilObservationBundle(
                laboratory=LaboratorySoilObservations(origin=ObservationOrigin.LABORATORY_MEASURED, soil_ph=7.1)
            ),
            climate_context=ClimateContextInput(
                origin=ObservationOrigin.MAPPED_OBSERVATION,
                is_available=True,
                annual_rainfall_mm=850.0,
            ),
            irrigation_water=IrrigationWaterContextInput(
                availability_origin=ObservationOrigin.FARMER_REPORTED,
                irrigation_available=False,
                reliability="rainfed",
            ),
            target_crops=["soybean"],
        )
        rec = evaluate_crop_recommendations(db, analysis_input=analysis_input, owner_id="farmer-nagpur-1")
        assert len(rec.ranked_recommendations) == 0
        soy_eval = next(c for c in rec.insufficient_evidence_candidates if c.canonical_crop_code == "soybean")
        assert soy_eval.suitability_state == SuitabilityState.INSUFFICIENT_EVIDENCE
    finally:
        db.close()
        eng.dispose()


def test_vidarbha_batch_resumable_tls_failure_tracking_and_idempotent_deduplication():
    db, eng = _new_session()
    try:
        pdf_2025 = _build_minimal_pdf([
            "Chickpea variety JAKI-9218 Rabi sowing October 15 to November 15 in Akola and Amravati Assured Rainfall Zone.",
        ])
        attempt_counter = {"crida": 0, "pdkv": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            u = str(request.url)
            if "icar-crida.res.in" in u:
                attempt_counter["crida"] += 1
                raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired")
            attempt_counter["pdkv"] += 1
            return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=pdf_2025)

        transport = httpx.MockTransport(handler)
        batch1 = run_vidarbha_evidence_batch(
            db,
            source_keys=["pdkv_joint_agresco_2025_en", "icar_crida_nagpur_contingency_plan"],
            triggered_by="admin-1",
            transport=transport,
        )
        assert batch1["succeeded_count"] == 1
        assert batch1["failed_count"] == 1
        assert batch1["results"][1]["status"] == "tls_verification_failed"
        assert "CERTIFICATE_VERIFY_FAILED" in (batch1["results"][1]["error"] or "")

        # Verify source telemetry persisted in registry
        crida_src = db.query(DataSourceRegistryModel).filter(
            DataSourceRegistryModel.source_key == "icar_crida_nagpur_contingency_plan"
        ).first()
        assert crida_src is not None
        assert crida_src.ingestion_status == "tls_verification_failed"
        assert crida_src.access_status == "unavailable"
        assert crida_src.last_attempted_at is not None

        # Retry with resume_failed_only=True: skips already-ingested PDKV 2025 EN and retries only CRIDA
        before_pdkv_calls = attempt_counter["pdkv"]
        batch2 = run_vidarbha_evidence_batch(
            db,
            source_keys=["pdkv_joint_agresco_2025_en", "icar_crida_nagpur_contingency_plan"],
            triggered_by="admin-1",
            transport=transport,
            resume_failed_only=True,
        )
        assert attempt_counter["pdkv"] == before_pdkv_calls
        assert batch2["skipped_already_ingested_count"] == 1
        assert batch2["failed_count"] == 1

        # Running full batch again deduplicates PDKV 2025 EN without duplicate docs/candidates
        cand_count_before = db.query(AgriculturalEvidenceCandidateModel).count()
        batch3 = run_vidarbha_evidence_batch(
            db,
            source_keys=["pdkv_joint_agresco_2025_en"],
            triggered_by="admin-1",
            transport=transport,
            resume_failed_only=False,
        )
        assert batch3["deduplicated_count"] == 1
        assert db.query(AgriculturalEvidenceCandidateModel).count() == cand_count_before
    finally:
        db.close()
        eng.dispose()


def test_alembic_017_migration_chain_and_vidarbha_admin_api_contracts():
    tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_db.close()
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
        command.stamp(cfg, "017_phase5b_vidarbha_evidence_batch1")
        command.downgrade(cfg, "016_phase5a_evidence_activation")
        command.upgrade(cfg, "017_phase5b_vidarbha_evidence_batch1")

        with eng.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert rev == "017_phase5b_vidarbha_evidence_batch1"
            cand_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(agri_evidence_candidates)")).fetchall()}
            assert {"evidence_category", "source_region_zone", "taluka_exceptions", "language_code"}.issubset(cand_cols)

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
        with TestClient(app, raise_server_exceptions=True) as client:
            r_src = client.get("/api/v1/evidence-activation/sources")
            assert r_src.status_code == 200, r_src.text
            keys = {s["source_key"] for s in r_src.json()}
            assert set(VIDARBHA_BATCH1_SOURCE_KEYS).issubset(keys)

            r_ready = client.get("/api/v1/evidence-activation/readiness")
            assert r_ready.status_code == 200, r_ready.text
            ready_json = r_ready.json()
            assert len(ready_json["vidarbha_batch1_cohort"]) == 6
            assert "contingency_candidates_count" in ready_json
            assert "source_ingestion_statuses" in ready_json

            # Ensure historical source temporal status defaults cleanly
            r_cands = client.get("/api/v1/evidence-activation/candidates?evidence_category=contingency_plan&language_code=en")
            assert r_cands.status_code == 200, r_cands.text
    finally:
        app.dependency_overrides.clear()
        if os.path.exists(tmp_db.name):
            os.unlink(tmp_db.name)
