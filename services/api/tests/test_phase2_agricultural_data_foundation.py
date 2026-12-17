"""Phase 2 Agricultural Data Foundation regression tests."""

from __future__ import annotations

import io
import json
import os
import tempfile
import uuid
from datetime import date
from pathlib import Path

import openpyxl
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cropnet.services.api.app.core.database import get_db
from cropnet.services.api.app.core.security import CurrentUser, get_current_user, require_admin
from cropnet.services.api.app.main import app
from cropnet.services.api.app.models.data_foundation import (
    ApyObservationModel,
    CropAliasMappingModel,
    DataValidationIssueModel,
    EvidenceReviewAuditModel,
)
from cropnet.services.api.app.models.soil_and_farm import Base
from cropnet.services.api.app.services.data_foundation.apy_ingestor import (
    DEFAULT_APY_CSV_PATH,
    ingest_apy_dataset,
)
from cropnet.services.api.app.services.data_foundation.crop_aliases import (
    ensure_canonical_crops_seeded,
    resolve_crop_alias,
)
from cropnet.services.api.app.services.data_foundation.provider_integration import (
    capture_soil_provider_metadata_and_snapshot,
    normalize_climate_observation,
)
from cropnet.services.api.app.services.data_foundation.university_evidence import (
    EvidencePipelineError,
    list_approved_evidence_candidates,
    transition_evidence_status,
)
from cropnet.services.api.app.services.weather_providers.base import WeatherProviderUnavailableError


def _build_minimal_text_pdf(text_lines: list[str]) -> bytes:
    """Create a valid minimal PDF 1.4 containing extractable Helvetica text lines."""
    escaped = []
    y = 740
    for line in text_lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        escaped.append(f"1 0 0 1 50 {y} Tm ({safe}) Tj")
        y -= 18
    stream_body = "BT /F1 11 Tf\n" + "\n".join(escaped) + "\nET\n"
    stream_bytes = stream_body.encode("latin-1")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1") + stream_bytes + b"endstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.write(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return buf.getvalue()


@pytest.fixture()
def isolated_db():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "phase2_test.db"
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


# ── 1. Canonical Maharashtra APY Ingestion, Null Retention, Anomalies & Idempotency ──


def test_canonical_maharashtra_apy_csv_ingestion_nulls_staleness_and_idempotency(isolated_db):
    assert DEFAULT_APY_CSV_PATH.exists()
    raw_bytes = DEFAULT_APY_CSV_PATH.read_bytes()

    summary1 = ingest_apy_dataset(
        isolated_db,
        raw_bytes=raw_bytes,
        filename="maharashtra_apy_canonical.csv",
        version_label="1997-2019-canonical",
        dataset_title="Maharashtra Canonical APY Dataset",
        source_last_updated=date(2019, 12, 31),
    )
    assert summary1.records_total == 17922
    assert summary1.records_ingested == 17922
    assert summary1.duplicate_count == 0
    assert summary1.anomaly_count >= 307
    assert summary1.is_stale is True
    assert "2019" in (summary1.freshness_note or "")

    # Verify missing production rows retain NULL production & NULL yield (never fabricated 0)
    missing_prod_rows = (
        isolated_db.query(ApyObservationModel)
        .filter(ApyObservationModel.production_tonnes.is_(None))
        .all()
    )
    assert len(missing_prod_rows) == 307
    assert all(r.yield_tonnes_per_hectare is None for r in missing_prod_rows)
    assert all(r.has_anomaly for r in missing_prod_rows)

    issues_count = (
        isolated_db.query(DataValidationIssueModel)
        .filter(DataValidationIssueModel.issue_code == "missing_production_with_zero_source_yield")
        .count()
    )
    assert issues_count == 307

    # Checksum idempotency
    summary2 = ingest_apy_dataset(
        isolated_db,
        raw_bytes=raw_bytes,
        filename="maharashtra_apy_canonical.csv",
        version_label="1997-2019-canonical",
        dataset_title="Maharashtra Canonical APY Dataset",
    )
    assert summary2.status == "already_ingested"
    assert summary2.dataset_version_id == summary1.dataset_version_id


def test_apy_xlsx_unit_normalization_duplicate_detection_and_version_immutability(isolated_db):
    curr_year = date.today().year
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["state", "district", "crop", "crop_year", "season", "area", "production", "yield"])
    ws.append(["Maharashtra", "Nashik", "Soyabean", f"{curr_year}-{str(curr_year + 1)[-2:]}", "Kharif", 2.5, 5.0, 2000.0])
    ws.append(["Maharashtra", "Nashik", "Soyabean", f"{curr_year}-{str(curr_year + 1)[-2:]}", "Kharif", 2.5, 5.0, 2000.0])  # duplicate
    ws.append(["Maharashtra", "Nashik", "Onion", f"{curr_year}-{str(curr_year + 1)[-2:]}", "Rabi", 1.0, None, 0.0])  # missing production
    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    res = ingest_apy_dataset(
        isolated_db,
        raw_bytes=xlsx_bytes,
        filename=f"des_export_{curr_year}.xlsx",
        version_label=f"{curr_year}-v1",
        dataset_title=f"DES APY Export {curr_year}",
        area_unit="000 hectares",
        production_unit="000 tonnes",
        yield_unit="kg/ha",
    )
    assert res.records_ingested == 3
    assert res.duplicate_count == 1
    assert res.is_stale is False

    soy = (
        isolated_db.query(ApyObservationModel)
        .filter(ApyObservationModel.crop_name_raw == "Soyabean")
        .first()
    )
    assert soy.area_hectares == pytest.approx(2500.0)
    assert soy.production_tonnes == pytest.approx(5000.0)
    assert soy.yield_tonnes_per_hectare == pytest.approx(2.0)
    assert soy.raw_area == pytest.approx(2.5)

    # Attempt to overwrite existing version_label with modified file -> rejected
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["state", "district", "crop", "crop_year", "season", "area", "production", "yield"])
    ws2.append(["Maharashtra", "Pune", "Wheat", curr_year, "Rabi", 1.0, 2.0, 2000.0])
    buf2 = io.BytesIO()
    wb2.save(buf2)

    with pytest.raises(Exception, match="already exists"):
        ingest_apy_dataset(
            isolated_db,
            raw_bytes=buf2.getvalue(),
            filename=f"des_export_{curr_year}_new.xlsx",
            version_label=f"{curr_year}-v1",
            dataset_title="Overwrite Attempt",
            area_unit="000 hectares",
        )


# ── 2. Multilingual Crop Aliases & Ambiguity Isolation ──


def test_multilingual_crop_aliases_and_explicit_ambiguity(isolated_db):
    ensure_canonical_crops_seeded(isolated_db)

    assert resolve_crop_alias(isolated_db, "सोयाबीन", language_hint="mr")["canonical_crop_code"] == "soybean"
    assert resolve_crop_alias(isolated_db, "तूर", language_hint="mr")["canonical_crop_code"] == "pigeon_pea"
    assert resolve_crop_alias(isolated_db, "चना", language_hint="hi")["canonical_crop_code"] == "chickpea"
    assert resolve_crop_alias(isolated_db, "Cotton(lint)", language_hint="en")["canonical_crop_code"] == "cotton"

    # Aggregate/ambiguous APY labels MUST NOT be merged into one crop automatically
    amb = resolve_crop_alias(isolated_db, "Other Kharif pulses")
    assert amb["canonical_crop_code"] is None
    assert amb["status"] == "ambiguous_review_required"
    assert "pigeon_pea" in amb["candidates"]


# ── 3. University PDF Extraction, Licence Gate, Evidence Lifecycle & Auth ──


def test_licence_gate_pdf_extraction_evidence_lifecycle_and_auth(isolated_db):
    admin_id = str(uuid.uuid4())
    farmer_id = str(uuid.uuid4())
    pdf_bytes = _build_minimal_text_pdf(
        [
            "Crop: Soybean",
            "Variety: JS-335, MACS-1188",
            "Agro-Climatic Zone: SC",
            "Season: Kharif",
            "Sowing Window: 15 June to 15 July",
            "Seed Rate: 75 kg/ha",
            "Soil Conditions: Medium to deep black well-drained soil",
        ]
    )

    try:
        farmer_client = _make_client(isolated_db, user_id=farmer_id, is_admin=False)
        # Non-admin blocked from admin ingestion & readiness stays accessible to signed-in users
        r_forbid = farmer_client.get("/api/v1/data-foundation/sources")
        assert r_forbid.status_code == 403

        r_readiness = farmer_client.get("/api/v1/data-foundation/readiness")
        assert r_readiness.status_code == 200
        readiness_body = r_readiness.json()
        subj_map = {s["subject"]: s for s in readiness_body["subjects"]}
        assert subj_map["spatial_boundaries_and_zones"]["statewide_coverage"] is False
        assert subj_map["apy_statistics"]["status"] == "missing"

        admin_client = _make_client(isolated_db, user_id=admin_id, is_admin=True)

        # 1. Uploading against access_pending MPKV source is blocked by licence gate
        blocked_pub = admin_client.post(
            "/api/v1/data-foundation/publications/ingest",
            data={
                "source_key": "mpkv_rahuri_pop",
                "version_label": "2025-ed1",
                "document_title": "MPKV Kharif PoP",
                "publisher_institution": "MPKV Rahuri",
            },
            files={"file": ("mpkv.pdf", pdf_bytes, "application/pdf")},
        )
        assert blocked_pub.status_code == 400
        assert "licence_status" in blocked_pub.text

        # 2. Register an explicitly verified-reusable institutional source and ingest PDF
        reg_resp = admin_client.post(
            "/api/v1/data-foundation/sources",
            json={
                "source_key": "mpkv_rahuri_verified_pop",
                "source_name": "MPKV Verified Extension PoP",
                "publisher": "MPKV Rahuri",
                "source_category": "university_advisory",
                "institution_type": "sau_mpkv",
                "geographic_coverage": "Western Maharashtra",
                "licence_name": "Verified Open Extension Reuse",
                "redistribution_allowed": True,
                "licence_status": "verified_reusable",
                "access_status": "available",
            },
        )
        assert reg_resp.status_code == 201, reg_resp.text

        pub_resp = admin_client.post(
            "/api/v1/data-foundation/publications/ingest",
            data={
                "source_key": "mpkv_rahuri_verified_pop",
                "version_label": "2025-ed1",
                "document_title": "MPKV Kharif PoP 2025",
                "publisher_institution": "MPKV Rahuri",
                "publication_date": "2025-05-01",
                "edition": "Ed. 2025",
            },
            files={"file": ("mpkv.pdf", pdf_bytes, "application/pdf")},
        )
        assert pub_resp.status_code == 201, pub_resp.text
        pub_data = pub_resp.json()
        assert pub_data["candidates_extracted"] == 1

        # Extracted candidate MUST NOT be operative before authorized approval
        assert list_approved_evidence_candidates(isolated_db) == []

        cands_resp = admin_client.get("/api/v1/data-foundation/evidence?review_status=pending_review")
        assert cands_resp.status_code == 200
        cands = cands_resp.json()
        assert len(cands) == 1
        cand = cands[0]
        assert cand["canonical_crop_code"] == "soybean"
        assert cand["agro_climatic_zone_code"] == "SC"
        assert "Page 1" in cand["page_or_table_ref"]
        assert "75 kg/ha" in cand["supporting_passage"]

        # Farmer (non-admin) CANNOT approve candidates
        farmer_client = _make_client(isolated_db, user_id=farmer_id, is_admin=False)
        forbid_rev = farmer_client.post(
            f"/api/v1/data-foundation/evidence/{cand['id']}/review",
            json={"target_status": "approved"},
        )
        assert forbid_rev.status_code == 403

        # Admin approves -> transitions to approved with audit log
        admin_client = _make_client(isolated_db, user_id=admin_id, is_admin=True)
        approve_resp = admin_client.post(
            f"/api/v1/data-foundation/evidence/{cand['id']}/review",
            json={"target_status": "approved", "comment": "Verified against MPKV 2025 table."},
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["review_status"] == "approved"
        assert approve_resp.json()["reviewed_by"] == admin_id
        assert len(list_approved_evidence_candidates(isolated_db, canonical_crop_code="soybean", zone_code="SC")) == 1

        audit_count = (
            isolated_db.query(EvidenceReviewAuditModel)
            .filter(EvidenceReviewAuditModel.candidate_id == cand["id"])
            .count()
        )
        assert audit_count == 2  # extracted->pending_review + pending_review->approved

        # Illegal transition (approved -> rejected) fails
        with pytest.raises(EvidencePipelineError, match="Illegal evidence review transition"):
            transition_evidence_status(
                isolated_db,
                candidate_id=cand["id"],
                target_status="rejected",
                reviewer_id=admin_id,
            )

        # Malformed / unsupported upload rejected cleanly
        bad_upload = admin_client.post(
            "/api/v1/data-foundation/apy/upload",
            data={"version_label": "bad", "dataset_title": "Bad"},
            files={"file": ("bad.txt", b"not csv", "text/plain")},
        )
        assert bad_upload.status_code == 400
    finally:
        app.dependency_overrides.clear()


# ── 4. Soil & Climate Provider Preservation (No Synthetic Fallbacks) ──


def test_soil_and_climate_providers_preserve_resolution_and_errors(isolated_db, monkeypatch):
    soil_res = capture_soil_provider_metadata_and_snapshot(
        isolated_db, geographic_key="Baramati", query_soilgrids=False
    )
    assert soil_res["soilgrids"]["spatial_resolution"] == "250m"
    assert soil_res["soilgrids"]["is_laboratory_measurement"] is False
    assert soil_res["bhoomi"]["availability_status"] == "access_pending"

    from cropnet.services.api.app.services.weather_providers.nasa_power import NASAPowerProvider

    def _fail_nasa(*args, **kwargs):
        raise WeatherProviderUnavailableError("NASA POWER", "Simulated network outage")

    monkeypatch.setattr(NASAPowerProvider, "get_climate_summary", _fail_nasa)

    clim_res = normalize_climate_observation(
        isolated_db,
        latitude=18.18,
        longitude=74.53,
        district_name="Pune",
        query_nasa_power=True,
        query_openweather=False,
    )
    assert clim_res["nasa_power"]["provider_status"] == "provider_error"
    assert clim_res["nasa_power"]["is_historical_reference"] is True


# ── 5. Alembic Migration 012 -> 013 Chain Compatibility ──


def test_alembic_migration_013_creates_data_foundation_tables():
    cropnet_root = Path(__file__).resolve().parents[3]
    alembic_ini = cropnet_root / "infra" / "db" / "alembic.ini"
    scripts_loc = cropnet_root / "infra" / "db" / "migrations"

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "mig013.db"
        db_url = f"sqlite:///{db_file}"
        cfg = Config(str(alembic_ini))
        cfg.set_main_option("script_location", str(scripts_loc))
        cfg.set_main_option("sqlalchemy.url", db_url)

        prev = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = db_url
        try:
            command.stamp(cfg, "012_phase1_geospatial_foundation")
            command.upgrade(cfg, "013_phase2_agricultural_data_foundation")

            eng = create_engine(db_url)
            with eng.connect() as conn:
                tables = {
                    r[0]
                    for r in conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    ).fetchall()
                }
                assert {
                    "agri_data_sources",
                    "agri_dataset_versions",
                    "agri_ingestion_runs",
                    "agri_validation_issues",
                    "agri_canonical_crops",
                    "agri_crop_aliases",
                    "agri_apy_statistics",
                    "agri_source_documents",
                    "agri_evidence_candidates",
                    "agri_evidence_review_audit",
                    "agri_soil_layer_records",
                    "agri_climate_observations",
                }.issubset(tables)
            eng.dispose()
        finally:
            if prev is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = prev
