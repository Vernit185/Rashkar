"""Phase 5A Agronomic Evidence Activation unit and integration tests."""

from __future__ import annotations

import io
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
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, require_admin
from cropnet.services.api.app.main import app
import cropnet.services.api.app.models  # noqa: F401
from cropnet.services.api.app.models.crop_knowledge_base import (
    CropKnowledgeAuditModel,
    CropKnowledgeFactModel,
)
from cropnet.services.api.app.models.data_foundation import (
    AgriculturalEvidenceCandidateModel,
    DatasetVersionModel,
    DataSourceRegistryModel,
    EvidenceReviewAuditModel,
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
    AllowlistSecurityError,
    EvidenceActivationError,
    OFFICIAL_EVIDENCE_SOURCES,
    PRIORITY_CROP_COHORT,
    VIDARBHA_DISTRICTS,
    check_source_licence_eligibility,
    compute_activation_readiness,
    get_document_page_preview,
    ingest_official_source_bytes,
    ingest_official_source_url,
    review_activation_candidate,
    seed_official_evidence_sources,
    update_source_licence_status,
    validate_allowlisted_url,
)
from cropnet.services.api.app.services.recommendations.engine import evaluate_crop_recommendations, get_recommendation_run
from cropnet.services.api.app.services.soil_ocr.ollama_client import (
    OllamaOCRClient,
    register_mock_transcription,
)


def _build_minimal_pdf_with_text(page_texts: list[str]) -> bytes:
    """Create a valid multi-page PDF embedding real Helvetica Type1 text streams for pypdf extraction."""
    # Lightweight deterministic PDF generator supporting ASCII text streams across N pages
    objects: list[bytes] = []
    # 1: Catalog, 2: Pages
    page_ids = []
    content_ids = []
    font_id = 3
    next_id = 4
    for _ in page_texts:
        page_ids.append(next_id)
        content_ids.append(next_id + 1)
        next_id += 2

    kids_ref = " ".join(f"{pid} 0 R" for pid in page_ids).encode("ascii")
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(b"2 0 obj\n<< /Type /Pages /Kids [" + kids_ref + b"] /Count " + str(len(page_ids)).encode("ascii") + b" >>\nendobj\n")
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for p_id, c_id, ptxt in zip(page_ids, content_ids, page_texts):
        objects.append(
            f"{p_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {c_id} 0 R >>\nendobj\n".encode("ascii")
        )
        lines = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in ptxt.splitlines()]
        stream_ops = ["BT", "/F1 10 Tf", "50 740 Td"]
        for ln in lines:
            stream_ops.append(f"({ln}) Tj")
            stream_ops.append("0 -14 Td")
        stream_ops.append("ET")
        stream_bytes = "\n".join(stream_ops).encode("latin-1", errors="replace")
        objects.append(
            f"{c_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return buf.getvalue()


def _build_image_only_pdf() -> bytes:
    img = Image.new("RGB", (60, 40), color=(240, 240, 240))
    pdf_buf = io.BytesIO()
    img.save(pdf_buf, format="PDF")
    return pdf_buf.getvalue()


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


def test_official_sources_registration_and_licence_gates(db_session):
    seed_official_evidence_sources(db_session)
    rows = {r.source_key: r for r in db_session.query(DataSourceRegistryModel).all()}

    expected_urls = {
        "mpkv_research_tech_recomm": "https://mpkv.ac.in/Research/ResearchTechRecomm",
        "vnmkv_profile_2026": "https://vnmkv.ac.in/static/documents/quicklinks/VNMKV_Profile_2026.pdf",
        "icar_kharif_agro_advisories_2025": "https://icar.gov.in/sites/default/files/Circulars/ICAR%20En-Kharif%20Agro-Advisories%20for%20Farmers%202025.pdf",
        "pdkv_yavatmal_research_activities": "https://www.pdkv.ac.in/?page_id=4040",
        "pdkv_extension_publications": "https://www.pdkv.ac.in/?page_id=2499",
        "dbskkv_joint_agresco_2021": "https://www.dbskkv.org/assets/pdf/recommendations/Joint%20Agresco-2021%20English%20Recommendations%20New%20Final.pdf",
        "vnmkv_recommended_technologies_2020": "https://vnmkv.ac.in/static/documents/home_research/ResearchRecommendation/Recommended-Technologies_2020.pdf",
    }
    for k, url in expected_urls.items():
        assert k in rows
        assert rows[k].source_url == url

    # MPKV / VNMKV / PDKV / DBSKKV remain permission_pending until explicitly verified
    for pending_key in (
        "mpkv_research_tech_recomm",
        "vnmkv_profile_2026",
        "pdkv_yavatmal_research_activities",
        "pdkv_extension_publications",
        "dbskkv_joint_agresco_2021",
        "vnmkv_recommended_technologies_2020",
    ):
        ok, _ = check_source_licence_eligibility(rows[pending_key])
        assert ok is False
        assert rows[pending_key].licence_status == "permission_pending"

    # ICAR Kharif 2025 allowed under non-commercial attribution, blocked under commercial deployment!
    icar = rows["icar_kharif_agro_advisories_2025"]
    assert icar.licence_status == "non_commercial_restricted"
    assert check_source_licence_eligibility(icar, deployment_usage_mode="non_commercial_advisory")[0] is True
    assert check_source_licence_eligibility(icar, deployment_usage_mode="commercial")[0] is False


def test_allowlisted_url_ingestion_redirects_dedup_and_page_provenance(db_session):
    seed_official_evidence_sources(db_session)

    # Reject non-HTTPS and non-allowlisted hosts
    with pytest.raises(AllowlistSecurityError):
        validate_allowlisted_url("http://mpkv.ac.in/Research/ResearchTechRecomm")
    with pytest.raises(AllowlistSecurityError):
        validate_allowlisted_url("https://untrusted-scraper.example.com/file.pdf")

    # Redirect escaping allowlisted host MUST be blocked
    def _escape_redirect_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example.com/payload.pdf"})

    src_row = db_session.query(DataSourceRegistryModel).filter_by(source_key="vnmkv_profile_2026").first()
    with pytest.raises(AllowlistSecurityError):
        ingest_official_source_url(
            db_session,
            source_key=src_row.source_key,
            transport=httpx.MockTransport(_escape_redirect_handler),
        )

    # Valid multi-page PDF via allowlisted ICAR URL with Cohort crop + Vidarbha districts
    pdf_bytes = _build_minimal_pdf_with_text(
        [
            (
                "Table 1: Vidarbha Kharif Crop Advisory\n"
                "Crop: Soybean\n"
                "Season: Kharif\n"
                "Sowing Window: 15 June to 10 July\n"
                "Soil: Medium to deep black well drained pH 6.0 - 7.5\n"
                "Rainfall: 600 - 1100 mm\n"
                "Region: Vidarbha\n"
            ),
            (
                "Page 2 Cohort Details\n"
                "Crop: Tur\n"
                "Variety: PKV Tara\n"
                "Seed Rate: 12 - 15 kg/ha\n"
                "Districts: Nagpur, Akola, Amravati\n"
            ),
        ]
    )

    def _icar_ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "application/pdf", "Content-Length": str(len(pdf_bytes))},
            content=pdf_bytes,
        )

    res1 = ingest_official_source_url(
        db_session,
        source_key="icar_kharif_agro_advisories_2025",
        transport=httpx.MockTransport(_icar_ok_handler),
        triggered_by="admin-1",
    )
    assert res1["status"] == "completed"
    assert res1["page_count"] == 2
    assert res1["candidates_extracted"] >= 5

    # Re-ingesting identical bytes deduplicates by SHA-256
    res2 = ingest_official_source_url(
        db_session,
        source_key="icar_kharif_agro_advisories_2025",
        transport=httpx.MockTransport(_icar_ok_handler),
        triggered_by="admin-1",
    )
    assert res2["status"] == "already_ingested"
    assert res2["dataset_version_id"] == res1["dataset_version_id"]

    # Candidates keep Vidarbha districts & exact page references and remain unapproved (pending_review)
    cands = db_session.query(AgriculturalEvidenceCandidateModel).all()
    assert all(c.review_status == "pending_review" for c in cands)
    soy_cands = [c for c in cands if c.canonical_crop_code == "soybean"]
    assert len(soy_cands) >= 3
    # Source region "Vidarbha" MUST NOT be auto-mapped to VRL/VRN/AR etc.
    assert all(c.agro_climatic_zone_code is None and c.zone_mapping_status == "unmapped_source_region" for c in soy_cands)
    assert set(soy_cands[0].vidarbha_districts_json) == set(VIDARBHA_DISTRICTS)
    assert "Page 1" in soy_cands[0].page_or_table_ref

    tur_cands = [c for c in cands if c.canonical_crop_code == "pigeon_pea"]
    assert len(tur_cands) >= 2
    assert any("Page 2" in c.page_or_table_ref for c in tur_cands)


def test_scanned_pdf_ocr_fallback_stays_pending_and_handles_offline(db_session):
    seed_official_evidence_sources(db_session)
    img_pdf = _build_image_only_pdf()

    # Offline OCR provider returns clean warning without synthetic candidates
    offline_ocr = OllamaOCRClient(host="http://127.0.0.1:19999", timeout=0.5, mock_mode=False)
    res_offline = ingest_official_source_bytes(
        db_session,
        source_key="dbskkv_joint_agresco_2021",
        raw_bytes=img_pdf,
        filename="scanned_agresco.pdf",
        mime_type="application/pdf",
        version_label="offline-test",
        ocr_client=offline_ocr,
    )
    assert res_offline["ocr_pages_count"] == 0
    assert res_offline["candidates_extracted"] == 0
    assert any("OCR" in w for w in res_offline["warnings"])

    # Mocked local OCR transcription stages extracted facts strictly as pending_review
    img = Image.new("RGB", (60, 40), color=(240, 240, 240))
    # Extract exact PNG bytes produced by pypdf page image decoding inside extractor
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(img_pdf))
    raw_img_bytes = reader.pages[0].images[0].data
    pil = Image.open(io.BytesIO(raw_img_bytes)).convert("RGB")
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    import hashlib
    sha = hashlib.sha256(buf.getvalue()).hexdigest()
    register_mock_transcription(
        sha,
        "Crop: Rice\nVariety: Karjat-3\nSeason: Kharif\nSeed Rate: 40 kg/ha\nRegion: Konkan\n",
    )

    mock_ocr = OllamaOCRClient(mock_mode=True)
    res_ocr = ingest_official_source_bytes(
        db_session,
        source_key="vnmkv_recommended_technologies_2020",
        raw_bytes=img_pdf,
        filename="scanned_vnmkv.pdf",
        mime_type="application/pdf",
        version_label="ocr-mock-test",
        ocr_client=mock_ocr,
    )
    assert res_ocr["ocr_pages_count"] == 1
    assert res_ocr["candidates_extracted"] >= 2
    ocr_cands = (
        db_session.query(AgriculturalEvidenceCandidateModel)
        .filter_by(document_id=res_ocr["document_id"])
        .all()
    )
    assert all(c.review_status == "pending_review" and c.extraction_method == "local_ocr_glm" for c in ocr_cands)


def test_review_governance_temporal_2025_isolation_and_phase4_preservation(db_session):
    seed_official_evidence_sources(db_session)

    # Ingest MPKV HTML (permission_pending) + ICAR 2025 PDF (non_commercial_restricted)
    html_bytes = b"""
    <html><head><title>MPKV Tech</title></head><body>
      <h2>Recommended Technologies</h2>
      <p>Crop: Maize<br/>Sowing Window: Kharif June-July<br/>Seed Rate: 18\n</p>
    </body></html>
    """
    mpkv_res = ingest_official_source_bytes(
        db_session,
        source_key="mpkv_research_tech_recomm",
        raw_bytes=html_bytes,
        filename="mpkv_tech.html",
        mime_type="text/html",
        version_label="mpkv-html-v1",
    )
    assert mpkv_res["candidates_extracted"] >= 1
    mpkv_cand = (
        db_session.query(AgriculturalEvidenceCandidateModel)
        .filter_by(document_id=mpkv_res["document_id"])
        .first()
    )

    # Approval MUST fail while MPKV licence_status is permission_pending
    with pytest.raises(EvidenceActivationError, match="permission_pending"):
        review_activation_candidate(
            db_session,
            candidate_id=mpkv_cand.id,
            action="approve",
            reviewer_id="admin-1",
            reviewer_email="admin@cropnet.in",
            reason="Attempt approve without permission",
        )

    # Seed an archived 2025 ICAR advisory covering Soybean across Vidarbha (season + soil + climate)
    icar_pdf = _build_minimal_pdf_with_text(
        [
            (
                "Table 2: Vidarbha Soybean Advisory 2025\n"
                "Crop: Soybean\n"
                "Season: Kharif\n"
                "Sowing Window: 15 June to 10 July\n"
                "Soil: 5.5 - 7.5 pH\n"
                "Rainfall: 600 - 1100 mm\n"
                "Region: Vidarbha\n"
            )
        ]
    )
    icar_res = ingest_official_source_bytes(
        db_session,
        source_key="icar_kharif_agro_advisories_2025",
        raw_bytes=icar_pdf,
        filename="icar_kharif_2025.pdf",
        mime_type="application/pdf",
        version_label="icar-2025-v1",
    )
    icar_cands = (
        db_session.query(AgriculturalEvidenceCandidateModel)
        .filter_by(document_id=icar_res["document_id"])
        .all()
    )

    # Baseline Phase 4 run BEFORE any approvals: historical run must record 0 ranked crops & stay unchanged later
    vidarbha_input_2025 = TypedAnalysisInput(
        owner_id="farmer-1",
        analysis_date=date(2025, 7, 1),
        administrative_context=AdministrativeContextInput(
            state="Maharashtra",
            district="Nagpur",
            coverage_status="verified_exact",
            is_spatial_verified=True,
        ),
        soil_observations=SoilObservationBundle(
            laboratory=LaboratorySoilObservations(soil_ph=6.5)
        ),
        climate_context=ClimateContextInput(
            origin=ObservationOrigin.MAPPED_OBSERVATION,
            is_available=True,
            annual_rainfall_mm=850.0,
        ),
        irrigation_water=IrrigationWaterContextInput(
            availability_origin=ObservationOrigin.FARMER_REPORTED,
            irrigation_available=True,
            reliability="reliable",
        ),
        manual_season_code="kharif",
        target_crops=["soybean"],
    )
    prior_run = evaluate_crop_recommendations(db_session, analysis_input=vidarbha_input_2025, owner_id="farmer-1")
    assert prior_run.ranked_recommendations == []
    assert prior_run.insufficient_evidence_candidates[0].canonical_crop_code == "soybean"

    # Tier 2 cannot establish hard constraint
    with pytest.raises(EvidenceActivationError, match="Tier 1"):
        review_activation_candidate(
            db_session,
            candidate_id=icar_cands[0].id,
            action="approve",
            reviewer_id="admin-1",
            reviewer_email="admin@cropnet.in",
            reason="Test tier guard",
            evidence_tier="tier_2",
            is_hard_constraint=True,
        )

    # Approve the 3 Vidarbha Soybean candidates as Tier 1 archived 2025 evidence
    for c in icar_cands:
        review_activation_candidate(
            db_session,
            candidate_id=c.id,
            action="approve",
            reviewer_id="admin-1",
            reviewer_email="admin@cropnet.in",
            reason="Verified against ICAR Kharif 2025 Table 2 for Vidarbha.",
            evidence_tier="tier_1",
        )

    # Audit trails populated immutably
    assert db_session.query(EvidenceReviewAuditModel).count() >= 6
    assert db_session.query(CropKnowledgeAuditModel).count() >= 3

    # Readiness check: Kharif 2025 Nagpur passes gate, Kharif 2026 Nagpur treats 2025 as archived, Pune does NOT get Vidarbha facts!
    ready_2025_nagpur = compute_activation_readiness(db_session, district="Nagpur", target_year=2025)
    soy_2025 = next(x for x in ready_2025_nagpur["priority_cohort"] if x["canonical_crop_code"] == "soybean")
    assert soy_2025["passes_phase4_gate"] is True

    ready_2026_nagpur = compute_activation_readiness(db_session, district="Nagpur", target_year=2026)
    soy_2026 = next(x for x in ready_2026_nagpur["priority_cohort"] if x["canonical_crop_code"] == "soybean")
    assert soy_2026["passes_phase4_gate"] is False
    assert soy_2026["archived_or_stale_count"] >= 3

    ready_2025_pune = compute_activation_readiness(db_session, district="Pune", target_year=2025)
    soy_pune = next(x for x in ready_2025_pune["priority_cohort"] if x["canonical_crop_code"] == "soybean")
    assert soy_pune["passes_phase4_gate"] is False  # Never extrapolate Vidarbha to Pune!

    # Phase 4 evaluation in Kharif 2025 Nagpur now ranks Soybean, while Kharif 2026 Nagpur withholds it!
    run_2025 = evaluate_crop_recommendations(db_session, analysis_input=vidarbha_input_2025, owner_id="farmer-1")
    assert [c.canonical_crop_code for c in run_2025.ranked_recommendations] == ["soybean"]

    run_2026 = evaluate_crop_recommendations(
        db_session,
        analysis_input=vidarbha_input_2025.model_copy(update={"analysis_date": date(2026, 7, 1)}),
        owner_id="farmer-1",
    )
    assert run_2026.ranked_recommendations == []
    assert run_2026.insufficient_evidence_candidates[0].canonical_crop_code == "soybean"

    # Prior historical run snapshot remains untouched!
    reloaded_prior = get_recommendation_run(db_session, run_id=prior_run.run_id, owner_id="farmer-1")
    assert reloaded_prior.ranked_recommendations == []


def test_admin_evidence_api_authorization_preview_and_alembic_016():
    cropnet_root = Path(__file__).resolve().parents[3]
    alembic_ini = cropnet_root / "infra" / "db" / "alembic.ini"
    scripts_loc = cropnet_root / "infra" / "db" / "migrations"

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
        db_path = tf.name

    prev_db_env = os.environ.get("DATABASE_URL")
    try:
        db_url = f"sqlite:///{db_path}"
        os.environ["DATABASE_URL"] = db_url
        engine = create_engine(db_url, connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS recommendation_runs"))

        alembic_cfg = Config(str(alembic_ini))
        alembic_cfg.set_main_option("script_location", str(scripts_loc))
        alembic_cfg.set_main_option("sqlalchemy.url", db_url)
        command.stamp(alembic_cfg, "014_phase3_unified_crop_knowledge_base")
        command.upgrade(alembic_cfg, "016_phase5a_evidence_activation")

        SessionLocal = sessionmaker(bind=engine)
        admin_user = CurrentUser(user_id=uuid.uuid4(), email="admin@cropnet.in", is_admin=True)

        def _override_db():
            s = SessionLocal()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _override_db
        app.dependency_overrides[require_admin] = lambda: admin_user

        with TestClient(app) as client:
            srcs = client.get("/api/v1/evidence-activation/sources")
            assert srcs.status_code == 200
            keys = {s["source_key"] for s in srcs.json()}
            assert {s["source_key"] for s in OFFICIAL_EVIDENCE_SOURCES}.issubset(keys)

            pdf_bytes = _build_minimal_pdf_with_text(
                ["Crop: Chickpea\nSeason: Rabi\nSoil: 6.0 - 7.5 pH\nDistricts: Akola\n"]
            )
            up = client.post(
                "/api/v1/evidence-activation/sources/icar_kharif_agro_advisories_2025/upload",
                files={"file": ("icar_sample.pdf", pdf_bytes, "application/pdf")},
                data={"version_label": "api-test-v1"},
            )
            assert up.status_code == 201
            doc_id = up.json()["document_id"]

            prev = client.get(f"/api/v1/evidence-activation/documents/{doc_id}/preview?page_number=1")
            assert prev.status_code == 200
            assert prev.json()["preview_available"] is True
            assert "Chickpea" in prev.json()["pages"][0]["text"]

            missing_pg = client.get(f"/api/v1/evidence-activation/documents/{doc_id}/preview?page_number=99")
            assert missing_pg.status_code == 200
            assert missing_pg.json()["preview_available"] is False

            ready = client.get("/api/v1/evidence-activation/readiness")
            assert ready.status_code == 200
            assert len(ready.json()["priority_cohort"]) == len(PRIORITY_CROP_COHORT)

        # Verify non-admin user is rejected with 403 once require_admin override removed
        app.dependency_overrides.clear()
        app.dependency_overrides[get_db] = _override_db
        from cropnet.services.api.app.core.security import get_current_user
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            user_id=uuid.uuid4(), email="farmer@cropnet.in", is_admin=False
        )
        with TestClient(app) as non_admin_client:
            assert non_admin_client.get("/api/v1/evidence-activation/sources").status_code == 403
            assert non_admin_client.get("/api/v1/evidence-activation/candidates").status_code == 403

        app.dependency_overrides.clear()
        engine.dispose()
    finally:
        if prev_db_env is not None:
            os.environ["DATABASE_URL"] = prev_db_env
        else:
            os.environ.pop("DATABASE_URL", None)
        if os.path.exists(db_path):
            os.remove(db_path)
