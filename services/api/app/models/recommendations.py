"""SQLAlchemy ORM model for immutable Phase 4 Deterministic Recommendation Runs."""

from __future__ import annotations

import uuid
from datetime import datetime
from sqlalchemy import Column, Date, DateTime, JSON, String

from cropnet.services.api.app.models.soil_and_farm import Base


class RecommendationRunModel(Base):
    """Immutable snapshot of a Phase 4 deterministic crop recommendation run."""

    __tablename__ = "recommendation_runs"

    id = Column(String(64), primary_key=True, default=lambda: f"rec_{uuid.uuid4().hex[:16]}")
    parent_run_id = Column(String(64), nullable=True, index=True)
    owner_id = Column(String(36), nullable=False, index=True)
    farm_id = Column(String(36), nullable=True, index=True)

    engine_version = Column(String(64), nullable=False)
    knowledge_snapshot_version = Column(String(128), nullable=False)
    analysis_date = Column(Date, nullable=False)

    season_code = Column(String(48), nullable=True)
    season_derivation_mode = Column(String(48), nullable=False, default="unavailable")

    input_hash = Column(String(64), nullable=False, index=True)
    evidence_snapshot_hash = Column(String(64), nullable=False, index=True)

    farm_input_snapshot_json = Column(JSON, nullable=False)
    spatial_snapshot_json = Column(JSON, nullable=False)
    evidence_snapshot_json = Column(JSON, nullable=False)
    result_payload_json = Column(JSON, nullable=False)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
