"""Unified Phase 3 Agronomic Crop Knowledge Base service with evidence governance, conflicts, cycles, varieties, and coverage."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.crop_knowledge_base import (
    CropKnowledgeCycleModel,
    CropKnowledgeAuditModel,
    CropKnowledgeConflictModel,
    CropKnowledgeFactModel,
    CropRotationIntercroppingModel,
    CropVarietyModel,
)
from cropnet.services.api.app.models.data_foundation import (
    CanonicalCropIdentityModel,
    CropAliasMappingModel,
)
from cropnet.services.api.app.schemas.agriculture_intelligence import EvidenceTier
from cropnet.services.api.app.services.agriculture_intelligence.evidence_gate import (
    EvidenceGate,
)
from cropnet.services.api.app.services.crop_knowledge.canonical_registry import (
    CANONICAL_CROP_BY_CODE,
    MAHARASHTRA_CANONICAL_CROPS,
    resolve_canonical_crop_id,
)
from cropnet.services.api.app.services.crop_knowledge.seed_data import CROPS_DATA
from cropnet.services.api.app.services.data_foundation.crop_aliases import (
    ensure_canonical_crops_seeded,
)
from cropnet.services.api.app.services.geospatial.constants import (
    AGRO_CLIMATIC_ZONE_BY_CODE,
)

VALID_TIERS = ("tier_1", "tier_2", "tier_3", "legacy_unverified")
VALID_STATUSES = ("imported", "extracted", "pending_review", "approved", "rejected", "superseded")
VALID_DIMENSIONS = (
    "soil",
    "climate",
    "season_sowing",
    "duration",
    "water_irrigation",
    "seed_rate",
    "spacing",
    "nutrient_guidance",
    "crop_protection",
    "heat_threshold",
    "regional_suitability",
)
VALID_GEO_SCOPES = ("state", "agro_climatic_zone", "district", "taluka", "soil_mapping_unit")
PERENNIAL_CYCLE_CODES = (
    "ambiya_bahar",
    "mrig_bahar",
    "hasta_bahar",
    "perennial_continuous",
    "adsali",
    "pre_seasonal",
    "suru",
)
ANNUAL_CYCLE_CODES = ("kharif", "rabi", "summer", "zaid", "autumn", "whole_year")
ALLOWED_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    "imported": ("extracted", "pending_review", "rejected"),
    "extracted": ("pending_review", "rejected"),
    "pending_review": ("approved", "rejected"),
    "approved": ("superseded",),
    "rejected": ("pending_review",),
    "superseded": (),
}

COVERAGE_DIMENSIONS = (
    "varieties",
    "soil",
    "climate",
    "season_sowing",
    "water_irrigation",
    "cultivation_practices",
    "rotation_intercropping",
)


class KnowledgeGovernanceError(ValueError):
    """Raised when an evidence-tier rule, conflict check, cycle constraint, or review transition is violated."""


def ensure_unified_catalogue_seeded(db: Session) -> int:
    """Idempotently seed all 52 authoritative Maharashtra crops and aliases."""
    return ensure_canonical_crops_seeded(db)


def _resolve_crop_or_raise(crop_ref: str, db: Optional[Session] = None) -> str:
    code = resolve_canonical_crop_id(crop_ref, db=db)
    if not code or code not in CANONICAL_CROP_BY_CODE:
        raise KnowledgeGovernanceError(
            f"Crop '{crop_ref}' could not be resolved to an approved canonical Maharashtra crop identity."
        )
    return code


def _validate_zone(zone_code: Optional[str]) -> Optional[str]:
    if not zone_code:
        return None
    z = zone_code.strip().upper()
    if z not in AGRO_CLIMATIC_ZONE_BY_CODE:
        raise KnowledgeGovernanceError(
            f"Invalid agro-climatic zone '{zone_code}'. Must be one of {sorted(AGRO_CLIMATIC_ZONE_BY_CODE.keys())}."
        )
    return z


def _validate_tier(evidence_tier: str, is_hard_constraint: bool = False) -> str:
    if evidence_tier not in VALID_TIERS:
        raise KnowledgeGovernanceError(f"Unsupported evidence_tier '{evidence_tier}'. Must be one of {VALID_TIERS}.")
    if is_hard_constraint and evidence_tier != "tier_1":
        raise KnowledgeGovernanceError(
            f"Evidence hierarchy violation: only 'tier_1' sources may authorize hard agronomic constraints (received '{evidence_tier}')."
        )
    return evidence_tier


def _record_audit(
    db: Session,
    *,
    entity_type: str,
    entity_id: str,
    previous_status: Optional[str],
    new_status: str,
    actor_id: str,
    actor_email: Optional[str] = None,
    comment: Optional[str] = None,
    snapshot: Optional[Dict[str, Any]] = None,
) -> None:
    db.add(
        CropKnowledgeAuditModel(
            entity_type=entity_type,
            entity_id=entity_id,
            previous_status=previous_status,
            new_status=new_status,
            actor_id=actor_id,
            actor_email=actor_email,
            comment=comment,
            snapshot_json=snapshot,
        )
    )


def _applicability_key(
    *,
    geographic_scope: str,
    zone_code: Optional[str],
    district_name: Optional[str],
    taluka_name: Optional[str],
    season_code: Optional[str],
) -> str:
    return "|".join(
        [
            geographic_scope or "",
            zone_code or "*",
            (district_name or "*").strip().lower(),
            (taluka_name or "*").strip().lower(),
            (season_code or "*").strip().lower(),
        ]
    )


def create_knowledge_fact(
    db: Session,
    *,
    crop_ref: str,
    dimension: str,
    parameter_key: str,
    value_raw: str,
    unit_raw: Optional[str] = None,
    value_normalized: Optional[str] = None,
    unit_normalized: Optional[str] = None,
    structured_value_json: Optional[Dict[str, Any]] = None,
    source_id: Optional[str] = None,
    dataset_version_id: Optional[str] = None,
    evidence_candidate_id: Optional[str] = None,
    page_or_table_ref: Optional[str] = None,
    supporting_passage: Optional[str] = None,
    geographic_scope: str = "agro_climatic_zone",
    agro_climatic_zone_code: Optional[str] = None,
    district_name: Optional[str] = None,
    taluka_name: Optional[str] = None,
    soil_mapping_unit_code: Optional[str] = None,
    season_code: Optional[str] = None,
    soil_conditions_note: Optional[str] = None,
    valid_from: Optional[date] = None,
    valid_to: Optional[date] = None,
    evidence_tier: str = "tier_2",
    is_hard_constraint: bool = False,
    actor_id: str = "admin",
    initial_status: str = "pending_review",
) -> Tuple[CropKnowledgeFactModel, List[CropKnowledgeConflictModel]]:
    """Create a provenance-backed agronomic fact in non-operative state with automatic conflict detection."""
    ensure_unified_catalogue_seeded(db)
    crop_code = _resolve_crop_or_raise(crop_ref, db=db)

    if dimension not in VALID_DIMENSIONS:
        raise KnowledgeGovernanceError(f"Unsupported dimension '{dimension}'. Must be one of {VALID_DIMENSIONS}.")
    if geographic_scope not in VALID_GEO_SCOPES:
        raise KnowledgeGovernanceError(f"Unsupported geographic_scope '{geographic_scope}'.")
    z_code = _validate_zone(agro_climatic_zone_code)
    tier = _validate_tier(evidence_tier, is_hard_constraint=is_hard_constraint)

    if initial_status not in ("imported", "extracted", "pending_review"):
        raise KnowledgeGovernanceError(
            "Newly ingested agronomic facts must enter as 'imported', 'extracted', or 'pending_review'; direct operational activation is prohibited."
        )

    fact = CropKnowledgeFactModel(
        id=str(uuid.uuid4()),
        canonical_crop_code=crop_code,
        dimension=dimension,
        parameter_key=parameter_key.strip(),
        value_raw=value_raw.strip(),
        unit_raw=unit_raw,
        value_normalized=value_normalized if value_normalized is not None else value_raw.strip(),
        unit_normalized=unit_normalized or unit_raw,
        structured_value_json=structured_value_json,
        source_id=source_id,
        dataset_version_id=dataset_version_id,
        evidence_candidate_id=evidence_candidate_id,
        page_or_table_ref=page_or_table_ref,
        supporting_passage=supporting_passage,
        geographic_scope=geographic_scope,
        agro_climatic_zone_code=z_code,
        district_name=district_name,
        taluka_name=taluka_name,
        soil_mapping_unit_code=soil_mapping_unit_code,
        season_code=season_code,
        soil_conditions_note=soil_conditions_note,
        valid_from=valid_from,
        valid_to=valid_to,
        evidence_tier=tier,
        is_hard_constraint=is_hard_constraint,
        review_status=initial_status,
    )
    db.add(fact)
    db.flush()

    _record_audit(
        db,
        entity_type="fact",
        entity_id=fact.id,
        previous_status=None,
        new_status=initial_status,
        actor_id=actor_id,
        comment="Created candidate agronomic fact.",
        snapshot={"canonical_crop_code": crop_code, "parameter_key": parameter_key, "value_raw": value_raw},
    )

    # Detect conflicts against existing non-rejected, non-superseded facts for the exact same scope
    app_key = _applicability_key(
        geographic_scope=geographic_scope,
        zone_code=z_code,
        district_name=district_name,
        taluka_name=taluka_name,
        season_code=season_code,
    )
    peers = (
        db.query(CropKnowledgeFactModel)
        .filter(
            CropKnowledgeFactModel.canonical_crop_code == crop_code,
            CropKnowledgeFactModel.dimension == dimension,
            CropKnowledgeFactModel.parameter_key == parameter_key.strip(),
            CropKnowledgeFactModel.geographic_scope == geographic_scope,
            CropKnowledgeFactModel.review_status.notin_(("rejected", "superseded")),
            CropKnowledgeFactModel.id != fact.id,
        )
        .all()
    )

    conflicts_created: List[CropKnowledgeConflictModel] = []
    norm_new = (fact.value_normalized or fact.value_raw).strip().lower()
    for peer in peers:
        peer_app_key = _applicability_key(
            geographic_scope=peer.geographic_scope,
            zone_code=peer.agro_climatic_zone_code,
            district_name=peer.district_name,
            taluka_name=peer.taluka_name,
            season_code=peer.season_code,
        )
        if peer_app_key != app_key:
            continue
        norm_peer = (peer.value_normalized or peer.value_raw).strip().lower()
        if norm_peer != norm_new and (peer.source_id != fact.source_id or norm_peer != norm_new):
            conflict = CropKnowledgeConflictModel(
                id=str(uuid.uuid4()),
                canonical_crop_code=crop_code,
                dimension=dimension,
                parameter_key=parameter_key.strip(),
                applicability_key=app_key,
                fact_a_id=peer.id,
                fact_b_id=fact.id,
                value_a=peer.value_raw,
                value_b=fact.value_raw,
                source_a_id=peer.source_id,
                source_b_id=fact.source_id,
                status="unresolved",
            )
            db.add(conflict)
            conflicts_created.append(conflict)

    db.commit()
    db.refresh(fact)
    return fact, conflicts_created


def review_knowledge_fact(
    db: Session,
    *,
    fact_id: str,
    target_status: str,
    reviewer_id: str,
    reviewer_email: Optional[str] = None,
    comment: Optional[str] = None,
    superseded_by_id: Optional[str] = None,
) -> CropKnowledgeFactModel:
    if target_status not in VALID_STATUSES:
        raise KnowledgeGovernanceError(f"Unsupported review status '{target_status}'.")
    fact = db.query(CropKnowledgeFactModel).filter(CropKnowledgeFactModel.id == fact_id).first()
    if fact is None:
        raise KnowledgeGovernanceError(f"Knowledge fact '{fact_id}' not found.")

    allowed = ALLOWED_TRANSITIONS.get(fact.review_status, ())
    if target_status not in allowed:
        raise KnowledgeGovernanceError(
            f"Illegal transition from '{fact.review_status}' to '{target_status}'."
        )

    if target_status == "approved":
        unresolved = (
            db.query(CropKnowledgeConflictModel)
            .filter(
                CropKnowledgeConflictModel.status == "unresolved",
                (CropKnowledgeConflictModel.fact_a_id == fact.id)
                | (CropKnowledgeConflictModel.fact_b_id == fact.id),
            )
            .first()
        )
        if unresolved is not None:
            raise KnowledgeGovernanceError(
                f"Fact '{fact.id}' has unresolved source conflict '{unresolved.id}'. "
                "Resolve the conflict explicitly before approving."
            )

        # Tier 3 exploratory facts cannot supersede an already-approved Tier 1 fact
        if fact.evidence_tier == "tier_3":
            tier1_peer = (
                db.query(CropKnowledgeFactModel)
                .filter(
                    CropKnowledgeFactModel.canonical_crop_code == fact.canonical_crop_code,
                    CropKnowledgeFactModel.dimension == fact.dimension,
                    CropKnowledgeFactModel.parameter_key == fact.parameter_key,
                    CropKnowledgeFactModel.review_status == "approved",
                    CropKnowledgeFactModel.evidence_tier == "tier_1",
                )
                .first()
            )
            if tier1_peer is not None:
                raise KnowledgeGovernanceError(
                    "Tier 3 exploratory evidence cannot override or displace approved Tier 1 institutional evidence."
                )

    prev = fact.review_status
    now = datetime.utcnow()
    fact.review_status = target_status
    fact.reviewed_by = reviewer_id
    fact.reviewed_at = now
    if comment is not None:
        fact.review_notes = comment
    if target_status == "superseded" and superseded_by_id:
        fact.superseded_by_id = superseded_by_id
    fact.updated_at = now

    _record_audit(
        db,
        entity_type="fact",
        entity_id=fact.id,
        previous_status=prev,
        new_status=target_status,
        actor_id=reviewer_id,
        actor_email=reviewer_email,
        comment=comment,
        snapshot={"evidence_tier": fact.evidence_tier, "value_raw": fact.value_raw},
    )
    db.commit()
    db.refresh(fact)
    return fact


def resolve_knowledge_conflict(
    db: Session,
    *,
    conflict_id: str,
    selected_fact_id: str,
    reviewer_id: str,
    reviewer_email: Optional[str] = None,
    resolution_notes: Optional[str] = None,
) -> CropKnowledgeConflictModel:
    conflict = db.query(CropKnowledgeConflictModel).filter(CropKnowledgeConflictModel.id == conflict_id).first()
    if conflict is None:
        raise KnowledgeGovernanceError(f"Conflict '{conflict_id}' not found.")
    if conflict.status == "resolved":
        raise KnowledgeGovernanceError(f"Conflict '{conflict_id}' is already resolved.")
    if selected_fact_id not in (conflict.fact_a_id, conflict.fact_b_id):
        raise KnowledgeGovernanceError("selected_fact_id must match either fact_a_id or fact_b_id.")

    other_fact_id = conflict.fact_b_id if selected_fact_id == conflict.fact_a_id else conflict.fact_a_id
    selected = db.query(CropKnowledgeFactModel).filter(CropKnowledgeFactModel.id == selected_fact_id).first()
    other = db.query(CropKnowledgeFactModel).filter(CropKnowledgeFactModel.id == other_fact_id).first()
    if not selected or not other:
        raise KnowledgeGovernanceError("Conflicting fact records could not be loaded.")

    if selected.evidence_tier == "tier_3" and other.evidence_tier == "tier_1":
        raise KnowledgeGovernanceError(
            "Evidence hierarchy violation: Tier 3 source cannot be selected over Tier 1 authoritative evidence."
        )

    now = datetime.utcnow()
    prev_sel = selected.review_status
    selected.review_status = "approved"
    selected.reviewed_by = reviewer_id
    selected.reviewed_at = now
    selected.review_notes = resolution_notes

    prev_oth = other.review_status
    other.review_status = "superseded" if prev_oth == "approved" else "rejected"
    other.superseded_by_id = selected.id if other.review_status == "superseded" else None
    other.reviewed_by = reviewer_id
    other.reviewed_at = now
    other.review_notes = f"Not selected during conflict resolution ({conflict.id})."

    conflict.status = "resolved"
    conflict.selected_fact_id = selected.id
    conflict.resolved_by = reviewer_id
    conflict.resolved_at = now
    conflict.resolution_notes = resolution_notes

    _record_audit(
        db,
        entity_type="fact",
        entity_id=selected.id,
        previous_status=prev_sel,
        new_status="approved",
        actor_id=reviewer_id,
        actor_email=reviewer_email,
        comment=f"Selected in conflict {conflict.id}: {resolution_notes or ''}",
    )
    _record_audit(
        db,
        entity_type="fact",
        entity_id=other.id,
        previous_status=prev_oth,
        new_status=other.review_status,
        actor_id=reviewer_id,
        actor_email=reviewer_email,
        comment=f"Displaced in conflict {conflict.id}.",
    )
    db.commit()
    db.refresh(conflict)
    return conflict


def create_crop_cycle(
    db: Session,
    *,
    crop_ref: str,
    cycle_type: str,
    cycle_code: str,
    cycle_label: str,
    agro_climatic_zone_code: Optional[str] = None,
    district_name: Optional[str] = None,
    sowing_or_pruning_window: Optional[str] = None,
    harvest_window: Optional[str] = None,
    duration_days_min: Optional[int] = None,
    duration_days_max: Optional[int] = None,
    source_id: Optional[str] = None,
    page_or_table_ref: Optional[str] = None,
    evidence_tier: str = "tier_2",
    approve_immediately: bool = False,
    reviewer_id: Optional[str] = None,
) -> CropKnowledgeCycleModel:
    crop_code = _resolve_crop_or_raise(crop_ref, db=db)
    spec = CANONICAL_CROP_BY_CODE[crop_code]
    z_code = _validate_zone(agro_climatic_zone_code)
    _validate_tier(evidence_tier, is_hard_constraint=False)

    # Never force perennial horticultural crops into annual seasonal cycles
    if spec.cycle_type == "perennial_horticultural" and cycle_type != "perennial_horticultural":
        raise KnowledgeGovernanceError(
            f"Perennial horticultural crop '{crop_code}' must use cycle_type='perennial_horticultural' (bahar/perennial cycles), not '{cycle_type}'."
        )
    if cycle_type == "perennial_horticultural" and cycle_code not in PERENNIAL_CYCLE_CODES:
        raise KnowledgeGovernanceError(
            f"Perennial cycle_code must be one of {PERENNIAL_CYCLE_CODES}; got '{cycle_code}'."
        )
    if cycle_type == "annual_seasonal" and cycle_code not in ANNUAL_CYCLE_CODES + ("adsali", "pre_seasonal", "suru"):
        raise KnowledgeGovernanceError(f"Unsupported annual cycle_code '{cycle_code}'.")

    status_val = "approved" if approve_immediately else "pending_review"
    row = CropKnowledgeCycleModel(
        id=str(uuid.uuid4()),
        canonical_crop_code=crop_code,
        cycle_type=cycle_type,
        cycle_code=cycle_code,
        cycle_label=cycle_label,
        agro_climatic_zone_code=z_code,
        district_name=district_name,
        sowing_or_pruning_window=sowing_or_pruning_window,
        harvest_window=harvest_window,
        duration_days_min=duration_days_min,
        duration_days_max=duration_days_max,
        source_id=source_id,
        page_or_table_ref=page_or_table_ref,
        evidence_tier=evidence_tier,
        review_status=status_val,
        reviewed_by=reviewer_id if approve_immediately else None,
        reviewed_at=datetime.utcnow() if approve_immediately else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def create_crop_variety(
    db: Session,
    *,
    crop_ref: str,
    variety_code: str,
    variety_name: str,
    releasing_institution: str,
    source_id: str,
    agro_climatic_zone_code: Optional[str] = None,
    district_applicability: Optional[str] = None,
    season_code: Optional[str] = None,
    duration_days_min: Optional[int] = None,
    duration_days_max: Optional[int] = None,
    traits_json: Optional[Dict[str, Any]] = None,
    dataset_version_id: Optional[str] = None,
    evidence_candidate_id: Optional[str] = None,
    page_or_table_ref: Optional[str] = None,
    valid_from: Optional[date] = None,
    valid_to: Optional[date] = None,
    evidence_tier: str = "tier_1",
    actor_id: str = "admin",
) -> CropVarietyModel:
    crop_code = _resolve_crop_or_raise(crop_ref, db=db)
    z_code = _validate_zone(agro_climatic_zone_code)
    _validate_tier(evidence_tier, is_hard_constraint=False)

    existing = (
        db.query(CropVarietyModel)
        .filter(
            CropVarietyModel.canonical_crop_code == crop_code,
            CropVarietyModel.variety_code == variety_code.strip(),
        )
        .first()
    )
    if existing is not None:
        raise KnowledgeGovernanceError(f"Variety '{variety_code}' is already registered for '{crop_code}'.")

    row = CropVarietyModel(
        id=str(uuid.uuid4()),
        canonical_crop_code=crop_code,
        variety_code=variety_code.strip(),
        variety_name=variety_name.strip(),
        releasing_institution=releasing_institution.strip(),
        agro_climatic_zone_code=z_code,
        district_applicability=district_applicability,
        season_code=season_code,
        duration_days_min=duration_days_min,
        duration_days_max=duration_days_max,
        traits_json=traits_json,
        source_id=source_id.strip(),
        dataset_version_id=dataset_version_id,
        evidence_candidate_id=evidence_candidate_id,
        page_or_table_ref=page_or_table_ref,
        valid_from=valid_from,
        valid_to=valid_to,
        evidence_tier=evidence_tier,
        review_status="pending_review",
        supplier_availability_claimed=False,
    )
    db.add(row)
    db.flush()
    _record_audit(
        db,
        entity_type="variety",
        entity_id=row.id,
        previous_status=None,
        new_status="pending_review",
        actor_id=actor_id,
        snapshot={"variety_code": variety_code, "source_id": source_id},
    )
    db.commit()
    db.refresh(row)
    return row


def review_variety(
    db: Session,
    *,
    variety_id: str,
    target_status: str,
    reviewer_id: str,
    reviewer_email: Optional[str] = None,
    comment: Optional[str] = None,
) -> CropVarietyModel:
    if target_status not in VALID_STATUSES:
        raise KnowledgeGovernanceError(f"Unsupported review status '{target_status}'.")
    row = db.query(CropVarietyModel).filter(CropVarietyModel.id == variety_id).first()
    if row is None:
        raise KnowledgeGovernanceError(f"Variety '{variety_id}' not found.")
    if target_status not in ALLOWED_TRANSITIONS.get(row.review_status, ()):
        raise KnowledgeGovernanceError(f"Illegal transition from '{row.review_status}' to '{target_status}'.")
    prev = row.review_status
    row.review_status = target_status
    row.reviewed_by = reviewer_id
    row.reviewed_at = datetime.utcnow()
    _record_audit(
        db,
        entity_type="variety",
        entity_id=row.id,
        previous_status=prev,
        new_status=target_status,
        actor_id=reviewer_id,
        actor_email=reviewer_email,
        comment=comment,
    )
    db.commit()
    db.refresh(row)
    return row


def create_rotation_intercropping(
    db: Session,
    *,
    relationship_type: str,
    primary_crop_ref: str,
    companion_or_previous_crop_ref: str,
    compatibility_status: str,
    nutrient_interaction: Optional[str] = None,
    pest_disease_carryover: Optional[str] = None,
    agro_climatic_zone_code: Optional[str] = None,
    season_code: Optional[str] = None,
    source_id: Optional[str] = None,
    page_or_table_ref: Optional[str] = None,
    evidence_tier: str = "tier_2",
    notes: Optional[str] = None,
    actor_id: str = "admin",
) -> CropRotationIntercroppingModel:
    if relationship_type not in ("rotation_preceding", "rotation_succeeding", "intercropping"):
        raise KnowledgeGovernanceError(f"Unsupported relationship_type '{relationship_type}'.")
    if compatibility_status not in ("scientifically_supported", "incompatible_avoid", "exploratory_unverified"):
        raise KnowledgeGovernanceError(f"Unsupported compatibility_status '{compatibility_status}'.")
    primary = _resolve_crop_or_raise(primary_crop_ref, db=db)
    companion = _resolve_crop_or_raise(companion_or_previous_crop_ref, db=db)
    z_code = _validate_zone(agro_climatic_zone_code)
    _validate_tier(evidence_tier, is_hard_constraint=False)
    if compatibility_status == "scientifically_supported" and not source_id:
        raise KnowledgeGovernanceError("Scientifically supported compatibility requires an explicit source_id.")

    row = CropRotationIntercroppingModel(
        id=str(uuid.uuid4()),
        relationship_type=relationship_type,
        primary_crop_code=primary,
        companion_or_previous_crop_code=companion,
        compatibility_status=compatibility_status,
        nutrient_interaction=nutrient_interaction,
        pest_disease_carryover=pest_disease_carryover,
        agro_climatic_zone_code=z_code,
        season_code=season_code,
        source_id=source_id,
        page_or_table_ref=page_or_table_ref,
        evidence_tier=evidence_tier,
        review_status="pending_review",
        notes=notes,
    )
    db.add(row)
    db.flush()
    _record_audit(
        db,
        entity_type="rotation",
        entity_id=row.id,
        previous_status=None,
        new_status="pending_review",
        actor_id=actor_id,
        snapshot={"primary": primary, "companion": companion, "status": compatibility_status},
    )
    db.commit()
    db.refresh(row)
    return row


def review_rotation_intercropping(
    db: Session,
    *,
    rotation_id: str,
    target_status: str,
    reviewer_id: str,
    reviewer_email: Optional[str] = None,
    comment: Optional[str] = None,
) -> CropRotationIntercroppingModel:
    if target_status not in VALID_STATUSES:
        raise KnowledgeGovernanceError(f"Unsupported review status '{target_status}'.")
    row = db.query(CropRotationIntercroppingModel).filter(CropRotationIntercroppingModel.id == rotation_id).first()
    if row is None:
        raise KnowledgeGovernanceError(f"Rotation/intercropping record '{rotation_id}' not found.")
    if target_status not in ALLOWED_TRANSITIONS.get(row.review_status, ()):
        raise KnowledgeGovernanceError(f"Illegal transition from '{row.review_status}' to '{target_status}'.")
    prev = row.review_status
    row.review_status = target_status
    row.reviewed_by = reviewer_id
    row.reviewed_at = datetime.utcnow()
    _record_audit(
        db,
        entity_type="rotation",
        entity_id=row.id,
        previous_status=prev,
        new_status=target_status,
        actor_id=reviewer_id,
        actor_email=reviewer_email,
        comment=comment,
    )
    db.commit()
    db.refresh(row)
    return row


def migrate_legacy_seed_rules(db: Session, *, actor_id: str = "system_legacy_migration") -> Dict[str, int]:
    """Migrate existing seed_data rules into unified crop_knowledge_facts while preserving honest evidence tiers."""
    ensure_unified_catalogue_seeded(db)
    existing_tags = {
        (f.canonical_crop_code, f.dimension, f.parameter_key, f.source_id or "")
        for f in db.query(CropKnowledgeFactModel).filter(CropKnowledgeFactModel.is_legacy_migrated.is_(True)).all()
    }

    migrated_verified = 0
    migrated_pending = 0

    for item in CROPS_DATA:
        c_code = resolve_canonical_crop_id(item["id"])
        if not c_code:
            continue

        def _add_legacy_fact(
            dimension: str,
            parameter_key: str,
            value_raw: str,
            src_id: Optional[str],
            ev_status: Optional[str],
            *,
            unit: Optional[str] = None,
            district: Optional[str] = None,
            taluka: Optional[str] = None,
            season: Optional[str] = None,
        ) -> None:
            nonlocal migrated_verified, migrated_pending
            key_tup = (c_code, dimension, parameter_key, src_id or "")
            if key_tup in existing_tags:
                return
            existing_tags.add(key_tup)

            gate_tier = EvidenceGate.get_tier(src_id, ev_status)
            if gate_tier == EvidenceTier.VERIFIED:
                tier_str = "tier_1"
                status_str = "approved"
                migrated_verified += 1
            elif gate_tier == EvidenceTier.CONDITIONALLY_SUPPORTED:
                tier_str = "tier_2"
                status_str = "pending_review"
                migrated_pending += 1
            else:
                tier_str = "legacy_unverified"
                status_str = "pending_review"
                migrated_pending += 1

            geo_scope = "taluka" if taluka else ("district" if district else "agro_climatic_zone")
            db.add(
                CropKnowledgeFactModel(
                    id=str(uuid.uuid4()),
                    canonical_crop_code=c_code,
                    dimension=dimension,
                    parameter_key=parameter_key,
                    value_raw=value_raw,
                    unit_raw=unit,
                    value_normalized=value_raw,
                    unit_normalized=unit,
                    source_id=src_id,
                    geographic_scope=geo_scope,
                    district_name=district,
                    taluka_name=taluka,
                    season_code=season,
                    evidence_tier=tier_str,
                    is_hard_constraint=False,
                    is_legacy_migrated=True,
                    review_status=status_str,
                    reviewed_by=actor_id if status_str == "approved" else None,
                    reviewed_at=datetime.utcnow() if status_str == "approved" else None,
                    review_notes=(
                        f"Honest legacy migration (source tier={gate_tier.value}, evidence_status={ev_status})."
                    ),
                )
            )

        soil = item.get("soil")
        if soil:
            _add_legacy_fact(
                "soil",
                "preferred_textures",
                json.dumps(soil.get("preferred_textures", [])),
                soil.get("source_id") or item.get("source_id"),
                soil.get("evidence_status"),
            )
            if soil.get("ph_tolerable_min") is not None or soil.get("ph_tolerable_max") is not None:
                _add_legacy_fact(
                    "soil",
                    "ph_tolerable_range",
                    f"{soil.get('ph_tolerable_min')} - {soil.get('ph_tolerable_max')}",
                    soil.get("source_id") or item.get("source_id"),
                    soil.get("evidence_status"),
                    unit="pH",
                )

        clim = item.get("climate")
        if clim:
            _add_legacy_fact(
                "climate",
                "temp_optimum_range",
                f"{clim.get('temp_optimum_min_c')} - {clim.get('temp_optimum_max_c')}",
                clim.get("source_id") or item.get("source_id"),
                clim.get("evidence_status"),
                unit="degC",
            )

        for sn in item.get("seasons", []):
            _add_legacy_fact(
                "season_sowing",
                f"sowing_window_{sn['season_name'].lower()}",
                sn["planting_window_maharashtra"],
                sn.get("source_id") or item.get("source_id"),
                "verified" if item.get("source_id") in ("mpkv_research_2023", "icrisat_chickpea_2010", "icar_nrcp_manage_2022") else "requires_pop_compendium",
                season=sn["season_name"].lower(),
            )

    db.commit()
    return {
        "migrated_approved_tier1": migrated_verified,
        "migrated_pending_review": migrated_pending,
    }


def _fact_to_dict(f: CropKnowledgeFactModel) -> Dict[str, Any]:
    return {
        "id": f.id,
        "canonical_crop_code": f.canonical_crop_code,
        "dimension": f.dimension,
        "parameter_key": f.parameter_key,
        "value_raw": f.value_raw,
        "unit_raw": f.unit_raw,
        "value_normalized": f.value_normalized,
        "unit_normalized": f.unit_normalized,
        "source_id": f.source_id,
        "page_or_table_ref": f.page_or_table_ref,
        "supporting_passage": f.supporting_passage,
        "geographic_scope": f.geographic_scope,
        "agro_climatic_zone_code": f.agro_climatic_zone_code,
        "district_name": f.district_name,
        "taluka_name": f.taluka_name,
        "season_code": f.season_code,
        "valid_from": f.valid_from.isoformat() if f.valid_from else None,
        "valid_to": f.valid_to.isoformat() if f.valid_to else None,
        "evidence_tier": f.evidence_tier,
        "is_hard_constraint": f.is_hard_constraint,
        "review_status": f.review_status,
    }


def get_operational_crop_profile(
    db: Session,
    crop_ref: str,
    *,
    zone_code: Optional[str] = None,
    district_name: Optional[str] = None,
    season_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Return ONLY approved, current, geographically applicable facts without ever fabricating missing knowledge."""
    ensure_unified_catalogue_seeded(db)
    crop_code = _resolve_crop_or_raise(crop_ref, db=db)
    spec = CANONICAL_CROP_BY_CODE[crop_code]
    z_filter = _validate_zone(zone_code)
    today = date.today()

    approved_facts = (
        db.query(CropKnowledgeFactModel)
        .filter(
            CropKnowledgeFactModel.canonical_crop_code == crop_code,
            CropKnowledgeFactModel.review_status == "approved",
        )
        .all()
    )

    applicable_facts: List[Dict[str, Any]] = []
    regional_specific_facts: List[Dict[str, Any]] = []
    stale_facts: List[Dict[str, Any]] = []

    for f in approved_facts:
        if f.valid_to is not None and f.valid_to < today:
            stale_facts.append(_fact_to_dict(f))
            continue

        if season_code and f.season_code and f.season_code.lower() != season_code.strip().lower():
            continue

        # Never extrapolate district/taluka/zone-specific facts as statewide!
        if z_filter is None and district_name is None:
            if f.geographic_scope == "state":
                applicable_facts.append(_fact_to_dict(f))
            else:
                regional_specific_facts.append(_fact_to_dict(f))
        else:
            matches_geo = f.geographic_scope == "state"
            if z_filter and f.agro_climatic_zone_code == z_filter:
                matches_geo = True
            if district_name and f.district_name and f.district_name.lower() == district_name.strip().lower():
                matches_geo = True
            if matches_geo:
                applicable_facts.append(_fact_to_dict(f))

    # Approved, non-stale varieties
    approved_varieties = (
        db.query(CropVarietyModel)
        .filter(
            CropVarietyModel.canonical_crop_code == crop_code,
            CropVarietyModel.review_status == "approved",
        )
        .all()
    )
    current_varieties = []
    for v in approved_varieties:
        if v.valid_to is not None and v.valid_to < today:
            continue
        if z_filter and v.agro_climatic_zone_code and v.agro_climatic_zone_code != z_filter:
            continue
        current_varieties.append(
            {
                "id": v.id,
                "variety_code": v.variety_code,
                "variety_name": v.variety_name,
                "releasing_institution": v.releasing_institution,
                "agro_climatic_zone_code": v.agro_climatic_zone_code,
                "district_applicability": v.district_applicability,
                "season_code": v.season_code,
                "duration_days_min": v.duration_days_min,
                "duration_days_max": v.duration_days_max,
                "source_id": v.source_id,
                "page_or_table_ref": v.page_or_table_ref,
                "evidence_tier": v.evidence_tier,
                "supplier_availability_claimed": v.supplier_availability_claimed,
            }
        )

    # Approved cycles
    approved_cycles = (
        db.query(CropKnowledgeCycleModel)
        .filter(
            CropKnowledgeCycleModel.canonical_crop_code == crop_code,
            CropKnowledgeCycleModel.review_status == "approved",
        )
        .all()
    )
    cycles_payload = [
        {
            "id": c.id,
            "cycle_type": c.cycle_type,
            "cycle_code": c.cycle_code,
            "cycle_label": c.cycle_label,
            "agro_climatic_zone_code": c.agro_climatic_zone_code,
            "sowing_or_pruning_window": c.sowing_or_pruning_window,
            "harvest_window": c.harvest_window,
            "duration_days_min": c.duration_days_min,
            "duration_days_max": c.duration_days_max,
            "source_id": c.source_id,
            "evidence_tier": c.evidence_tier,
        }
        for c in approved_cycles
    ]

    # Approved scientifically supported / incompatible rotations
    approved_rotations = (
        db.query(CropRotationIntercroppingModel)
        .filter(
            CropRotationIntercroppingModel.primary_crop_code == crop_code,
            CropRotationIntercroppingModel.review_status == "approved",
        )
        .all()
    )

    pending_count = (
        db.query(CropKnowledgeFactModel)
        .filter(
            CropKnowledgeFactModel.canonical_crop_code == crop_code,
            CropKnowledgeFactModel.review_status.in_(("imported", "extracted", "pending_review")),
        )
        .count()
    )
    unresolved_conflicts = (
        db.query(CropKnowledgeConflictModel)
        .filter(
            CropKnowledgeConflictModel.canonical_crop_code == crop_code,
            CropKnowledgeConflictModel.status == "unresolved",
        )
        .count()
    )

    has_operational = bool(applicable_facts or current_varieties or cycles_payload)
    if z_filter is None and district_name is None and not applicable_facts and regional_specific_facts:
        knowledge_status = "regional_only_not_statewide"
    else:
        knowledge_status = "approved_evidence_available" if has_operational else "insufficient_evidence"

    return {
        "canonical_crop_code": spec.canonical_code,
        "english_name": spec.english_name,
        "scientific_name": spec.scientific_name,
        "marathi_name": spec.marathi_name,
        "hindi_name": spec.hindi_name,
        "category": spec.category,
        "cycle_type": spec.cycle_type,
        "legacy_ids": list(spec.legacy_ids),
        "knowledge_status": knowledge_status,
        "operational_facts": applicable_facts,
        "regional_specific_facts": regional_specific_facts if (z_filter is None and district_name is None) else [],
        "stale_records": stale_facts,
        "approved_varieties": current_varieties,
        "approved_cycles": cycles_payload,
        "approved_rotations_intercropping": [
            {
                "id": r.id,
                "relationship_type": r.relationship_type,
                "companion_or_previous_crop_code": r.companion_or_previous_crop_code,
                "compatibility_status": r.compatibility_status,
                "nutrient_interaction": r.nutrient_interaction,
                "pest_disease_carryover": r.pest_disease_carryover,
                "agro_climatic_zone_code": r.agro_climatic_zone_code,
                "source_id": r.source_id,
            }
            for r in approved_rotations
        ],
        "governance_summary": {
            "pending_review_facts": pending_count,
            "unresolved_conflicts": unresolved_conflicts,
            "stale_approved_facts": len(stale_facts),
        },
    }


def compute_crop_knowledge_coverage(
    db: Session,
    *,
    category: Optional[str] = None,
    zone_code: Optional[str] = None,
    season_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Report identity vs verified agronomic coverage across all canonical crops and dimensions."""
    ensure_unified_catalogue_seeded(db)
    z_filter = _validate_zone(zone_code)
    today = date.today()

    facts = db.query(CropKnowledgeFactModel).all()
    varieties = db.query(CropVarietyModel).all()
    rotations = db.query(CropRotationIntercroppingModel).all()
    conflicts = (
        db.query(CropKnowledgeConflictModel)
        .filter(CropKnowledgeConflictModel.status == "unresolved")
        .all()
    )

    crops_report: List[Dict[str, Any]] = []
    crops_with_approved = 0

    for spec in MAHARASHTRA_CANONICAL_CROPS:
        if category and category.strip().lower() not in spec.category.lower():
            continue

        c_facts = [f for f in facts if f.canonical_crop_code == spec.canonical_code]
        if z_filter:
            c_facts = [f for f in c_facts if f.agro_climatic_zone_code == z_filter or f.geographic_scope == "state"]
        if season_code:
            c_facts = [f for f in c_facts if not f.season_code or f.season_code.lower() == season_code.strip().lower()]

        c_vars = [v for v in varieties if v.canonical_crop_code == spec.canonical_code]
        c_rots = [r for r in rotations if r.primary_crop_code == spec.canonical_code]
        c_confs = [c for c in conflicts if c.canonical_crop_code == spec.canonical_code]

        def _dim_status(dim_keys: Tuple[str, ...]) -> str:
            sub = [f for f in c_facts if f.dimension in dim_keys]
            if not sub:
                return "missing"
            if any(c.dimension in dim_keys for c in c_confs):
                return "conflicting"
            if any(f.review_status == "approved" and (f.valid_to is None or f.valid_to >= today) for f in sub):
                return "approved"
            if any(f.review_status == "approved" and f.valid_to is not None and f.valid_to < today for f in sub):
                return "stale"
            if any(f.review_status in ("imported", "extracted", "pending_review") for f in sub):
                return "pending_review"
            return "missing"

        def _list_status(items: List[Any]) -> str:
            if not items:
                return "missing"
            if any(i.review_status == "approved" and (getattr(i, "valid_to", None) is None or i.valid_to >= today) for i in items):
                return "approved"
            if any(i.review_status == "approved" and getattr(i, "valid_to", None) is not None and i.valid_to < today for i in items):
                return "stale"
            if any(i.review_status in ("imported", "extracted", "pending_review") for i in items):
                return "pending_review"
            return "missing"

        dimensions = {
            "identity": "approved",
            "varieties": _list_status(c_vars),
            "soil": _dim_status(("soil",)),
            "climate": _dim_status(("climate", "heat_threshold")),
            "season_sowing": _dim_status(("season_sowing", "duration")),
            "water_irrigation": _dim_status(("water_irrigation",)),
            "cultivation_practices": _dim_status(("seed_rate", "spacing", "nutrient_guidance", "crop_protection")),
            "rotation_intercropping": _list_status(c_rots),
        }
        has_any_approved = any(v == "approved" for k, v in dimensions.items() if k != "identity")
        if has_any_approved:
            crops_with_approved += 1

        crops_report.append(
            {
                "canonical_crop_code": spec.canonical_code,
                "english_name": spec.english_name,
                "category": spec.category,
                "cycle_type": spec.cycle_type,
                "overall_status": "verified_partial" if has_any_approved else "insufficient_evidence",
                "unresolved_conflicts_count": len(c_confs),
                "dimensions": dimensions,
            }
        )

    return {
        "total_canonical_crops": len(crops_report),
        "crops_with_approved_agronomic_evidence": crops_with_approved,
        "crops_identity_only_insufficient_evidence": len(crops_report) - crops_with_approved,
        "filters": {"category": category, "zone_code": z_filter, "season_code": season_code},
        "crops": crops_report,
    }
