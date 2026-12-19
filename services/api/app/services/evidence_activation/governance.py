"""Reviewer governance, Phase 3 operational promotion, document page preview, and Phase 4 completeness."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.crop_knowledge_base import (
    CropKnowledgeAuditModel,
    CropKnowledgeFactModel,
    CropRotationIntercroppingModel,
    CropVarietyModel,
)
from cropnet.services.api.app.models.data_foundation import (
    AgriculturalEvidenceCandidateModel,
    DatasetVersionModel,
    DataSourceRegistryModel,
    EvidenceReviewAuditModel,
    SourceDocumentModel,
)
from cropnet.services.api.app.services.crop_knowledge.canonical_registry import (
    CANONICAL_CROP_BY_CODE,
    MAHARASHTRA_CANONICAL_CROPS,
    resolve_canonical_crop_id,
)
from cropnet.services.api.app.services.crop_knowledge.unified_service import (
    ensure_unified_catalogue_seeded,
)
from cropnet.services.api.app.services.evidence_activation.sources_catalog import (
    PRIORITY_CROP_COHORT,
    VIDARBHA_BATCH1_PRIORITY_CROPS,
    VIDARBHA_DISTRICTS,
    check_source_licence_eligibility,
    seed_official_evidence_sources,
)
from cropnet.services.api.app.services.geospatial.constants import AGRO_CLIMATIC_ZONE_BY_CODE

_FACT_TYPE_TO_P3_DIM: Dict[str, Tuple[str, str]] = {
    "season_sowing": ("season_sowing", "sowing_window"),
    "soil": ("soil", "soil_conditions"),
    "climate": ("climate", "climate_requirement"),
    "water_irrigation": ("water_irrigation", "irrigation_requirement"),
    "duration": ("duration", "duration_days"),
    "seed_rate": ("seed_rate", "seed_rate"),
    "spacing": ("spacing", "spacing"),
    "nutrient_guidance": ("nutrient_guidance", "nutrient_guidance"),
    "crop_protection": ("crop_protection", "crop_protection"),
}

_QUANTITATIVE_REQUIRE_UNIT = {"soil", "climate", "water_irrigation", "duration", "seed_rate", "spacing"}


class EvidenceActivationError(ValueError):
    """Raised when licence gates, provenance, tier rules, or review checks fail."""


def update_source_licence_status(
    db: Session,
    *,
    source_key: str,
    licence_status: str,
    permitted_usage: Optional[str],
    reviewer_id: str,
    reason: str,
) -> DataSourceRegistryModel:
    if not reason or not reason.strip():
        raise EvidenceActivationError("A verification reason is required when updating source licence status.")
    allowed_statuses = (
        "verified_reusable",
        "non_commercial_restricted",
        "permission_pending",
        "access_pending",
        "restricted",
        "rejected",
    )
    if licence_status not in allowed_statuses:
        raise EvidenceActivationError(f"Invalid licence_status '{licence_status}'. Must be one of {allowed_statuses}.")

    src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.source_key == source_key).first()
    if src is None:
        raise EvidenceActivationError(f"Source '{source_key}' not found.")

    src.licence_status = licence_status
    if licence_status == "verified_reusable":
        src.access_status = "available"
        src.redistribution_allowed = True
    elif licence_status in ("restricted", "rejected"):
        src.access_status = "restricted"
        src.redistribution_allowed = False
    if permitted_usage is not None:
        src.permitted_usage = permitted_usage
    existing_note = src.notes or ""
    src.notes = f"{existing_note}\n[{datetime.utcnow().isoformat()}Z by {reviewer_id}] {licence_status}: {reason.strip()}".strip()
    src.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(src)
    return src


def get_document_page_preview(
    db: Session,
    *,
    document_id: str,
    page_number: Optional[int] = None,
) -> Dict[str, Any]:
    """Return page-by-page extracted preview and official URL metadata for admin review only."""
    doc = db.query(SourceDocumentModel).filter(SourceDocumentModel.id == document_id).first()
    if doc is None:
        raise EvidenceActivationError(f"Source document '{document_id}' not found.")

    src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.id == doc.source_id).first()
    pages = doc.extracted_pages_json or []

    if not pages:
        return {
            "document_id": doc.id,
            "document_title": doc.document_title,
            "publisher_institution": doc.publisher_institution,
            "source_key": src.source_key if src else None,
            "source_url": doc.source_url or (src.source_url if src else None),
            "licence_status": src.licence_status if src else "unknown",
            "preview_available": False,
            "unavailable_reason": "Extracted document page content is unavailable on disk/database; consult the official source URL.",
            "page_count": doc.page_count,
            "pages": [],
        }

    selected = (
        [p for p in pages if p.get("page_number") == page_number]
        if page_number is not None
        else pages
    )
    if page_number is not None and not selected:
        return {
            "document_id": doc.id,
            "document_title": doc.document_title,
            "publisher_institution": doc.publisher_institution,
            "source_key": src.source_key if src else None,
            "source_url": doc.source_url or (src.source_url if src else None),
            "licence_status": src.licence_status if src else "unknown",
            "preview_available": False,
            "unavailable_reason": f"Requested page {page_number} is not available (document has {doc.page_count} page(s)).",
            "page_count": doc.page_count,
            "pages": [],
        }

    return {
        "document_id": doc.id,
        "document_title": doc.document_title,
        "publisher_institution": doc.publisher_institution,
        "source_key": src.source_key if src else None,
        "source_url": doc.source_url or (src.source_url if src else None),
        "licence_status": src.licence_status if src else "unknown",
        "preview_available": True,
        "unavailable_reason": None,
        "page_count": doc.page_count,
        "ocr_pages_count": doc.ocr_pages_count,
        "pages": selected,
    }


def list_activation_candidates(
    db: Session,
    *,
    crop: Optional[str] = None,
    institution: Optional[str] = None,
    source_key: Optional[str] = None,
    district: Optional[str] = None,
    zone_code: Optional[str] = None,
    season: Optional[str] = None,
    review_status: Optional[str] = None,
    candidate_fact_type: Optional[str] = None,
    evidence_category: Optional[str] = None,
    language_code: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """List extracted candidates enriched with source licence, institution, and audit metadata."""
    q = (
        db.query(AgriculturalEvidenceCandidateModel, SourceDocumentModel, DataSourceRegistryModel)
        .join(SourceDocumentModel, AgriculturalEvidenceCandidateModel.document_id == SourceDocumentModel.id)
        .join(DataSourceRegistryModel, SourceDocumentModel.source_id == DataSourceRegistryModel.id)
    )
    if crop:
        resolved = resolve_canonical_crop_id(crop, db=db) or crop.strip().lower()
        q = q.filter(
            (AgriculturalEvidenceCandidateModel.canonical_crop_code == resolved)
            | (AgriculturalEvidenceCandidateModel.crop_name_raw.ilike(f"%{crop.strip()}%"))
        )
    if institution:
        q = q.filter(SourceDocumentModel.publisher_institution.ilike(f"%{institution.strip()}%"))
    if source_key:
        q = q.filter(DataSourceRegistryModel.source_key == source_key.strip())
    if district:
        q = q.filter(AgriculturalEvidenceCandidateModel.district_applicability.ilike(f"%{district.strip()}%"))
    if zone_code:
        q = q.filter(AgriculturalEvidenceCandidateModel.agro_climatic_zone_code == zone_code.strip().upper())
    if season:
        q = q.filter(AgriculturalEvidenceCandidateModel.season.ilike(f"%{season.strip()}%"))
    if review_status:
        q = q.filter(AgriculturalEvidenceCandidateModel.review_status == review_status.strip())
    if candidate_fact_type:
        q = q.filter(AgriculturalEvidenceCandidateModel.candidate_fact_type == candidate_fact_type.strip())
    if evidence_category:
        q = q.filter(AgriculturalEvidenceCandidateModel.evidence_category == evidence_category.strip())
    if language_code:
        q = q.filter(AgriculturalEvidenceCandidateModel.language_code == language_code.strip().lower())

    rows = q.order_by(AgriculturalEvidenceCandidateModel.created_at.desc()).limit(min(max(limit, 1), 500)).all()
    out: List[Dict[str, Any]] = []
    for cand, doc, src in rows:
        audits = (
            db.query(EvidenceReviewAuditModel)
            .filter(EvidenceReviewAuditModel.candidate_id == cand.id)
            .order_by(EvidenceReviewAuditModel.created_at.asc())
            .all()
        )
        out.append(
            {
                "id": cand.id,
                "document_id": doc.id,
                "document_title": doc.document_title,
                "publisher_institution": doc.publisher_institution,
                "source_key": src.source_key,
                "source_url": doc.source_url or src.source_url,
                "licence_status": src.licence_status,
                "licence_name": src.licence_name,
                "attribution_requirement": src.attribution_requirement,
                "review_status": cand.review_status,
                "candidate_fact_type": cand.candidate_fact_type,
                "crop_name_raw": cand.crop_name_raw,
                "canonical_crop_code": cand.canonical_crop_code,
                "ambiguous_crop_flag": cand.ambiguous_crop_flag,
                "variety": cand.variety,
                "extracted_value_raw": cand.extracted_value_raw,
                "extracted_value_normalized": cand.extracted_value_normalized,
                "extracted_unit": cand.extracted_unit,
                "missing_unit_flag": cand.missing_unit_flag,
                "evidence_tier": cand.evidence_tier,
                "temporal_status": cand.temporal_status,
                "applicable_year": cand.applicable_year,
                "agro_climatic_zone_raw": cand.agro_climatic_zone_raw,
                "agro_climatic_zone_code": cand.agro_climatic_zone_code,
                "zone_mapping_status": cand.zone_mapping_status,
                "source_region_zone": getattr(cand, "source_region_zone", None),
                "taluka_exceptions": getattr(cand, "taluka_exceptions", None),
                "evidence_category": getattr(cand, "evidence_category", "baseline_recommendation"),
                "language_code": getattr(cand, "language_code", getattr(doc, "language_code", "en")) or "en",
                "geography_original": cand.geography_original,
                "district_applicability": cand.district_applicability,
                "vidarbha_districts": cand.vidarbha_districts_json,
                "uncertain_geography_flag": cand.uncertain_geography_flag,
                "season": cand.season,
                "sowing_window": cand.sowing_window,
                "page_or_table_ref": cand.page_or_table_ref,
                "supporting_passage": cand.supporting_passage,
                "extraction_method": cand.extraction_method,
                "conflict_flags": cand.conflict_flags_json,
                "promoted_fact_id": cand.promoted_fact_id,
                "promoted_variety_id": cand.promoted_variety_id,
                "promoted_rotation_id": cand.promoted_rotation_id,
                "reviewed_by": cand.reviewed_by,
                "reviewed_at": cand.reviewed_at.isoformat() if cand.reviewed_at else None,
                "review_notes": cand.review_notes,
                "audit_trail": [
                    {
                        "previous_status": a.previous_status,
                        "new_status": a.new_status,
                        "actor_id": a.actor_id,
                        "actor_email": a.actor_email,
                        "comment": a.comment,
                        "created_at": a.created_at.isoformat(),
                    }
                    for a in audits
                ],
            }
        )
    return out


def review_activation_candidate(
    db: Session,
    *,
    candidate_id: str,
    action: str,  # approve | reject | request_correction
    reviewer_id: str,
    reviewer_email: Optional[str],
    reason: str,
    evidence_tier: Optional[str] = None,
    is_hard_constraint: bool = False,
    reviewed_canonical_crop_code: Optional[str] = None,
    reviewed_zone_code: Optional[str] = None,
    reviewed_district_applicability: Optional[str] = None,
    reviewed_value_normalized: Optional[str] = None,
    reviewed_unit: Optional[str] = None,
    reviewed_temporal_status: Optional[str] = None,
    deployment_usage_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Perform audited review (`approve`, `reject`, `request_correction`) and promote verified facts to Phase 3."""
    if not reason or not reason.strip():
        raise EvidenceActivationError("Reviewer reason is mandatory for all evidence review actions.")
    act = action.strip().lower()
    if act not in ("approve", "reject", "request_correction"):
        raise EvidenceActivationError(f"Unsupported review action '{action}'.")

    cand = db.query(AgriculturalEvidenceCandidateModel).filter(AgriculturalEvidenceCandidateModel.id == candidate_id).first()
    if cand is None:
        raise EvidenceActivationError(f"Evidence candidate '{candidate_id}' not found.")
    doc = db.query(SourceDocumentModel).filter(SourceDocumentModel.id == cand.document_id).first()
    src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.id == doc.source_id).first() if doc else None

    if cand.review_status in ("approved", "superseded"):
        raise EvidenceActivationError(f"Candidate '{candidate_id}' is already '{cand.review_status}' and cannot be re-transitioned here.")

    # Apply reviewer edits if supplied during correction or approval
    if reviewed_canonical_crop_code is not None:
        code = resolve_canonical_crop_id(reviewed_canonical_crop_code, db=db)
        if not code or code not in CANONICAL_CROP_BY_CODE:
            raise EvidenceActivationError(f"Invalid canonical_crop_code '{reviewed_canonical_crop_code}'.")
        cand.canonical_crop_code = code
        cand.ambiguous_crop_flag = False

    if reviewed_zone_code is not None:
        zc = reviewed_zone_code.strip().upper()
        if zc not in AGRO_CLIMATIC_ZONE_BY_CODE:
            raise EvidenceActivationError(f"Invalid ACZ code '{reviewed_zone_code}'.")
        cand.agro_climatic_zone_code = zc
        cand.zone_mapping_status = "mapped"
        cand.uncertain_geography_flag = False

    if reviewed_district_applicability is not None:
        cand.district_applicability = reviewed_district_applicability.strip()
        cand.uncertain_geography_flag = False

    if reviewed_value_normalized is not None:
        cand.extracted_value_normalized = reviewed_value_normalized.strip()
    if reviewed_unit is not None:
        cand.extracted_unit = reviewed_unit.strip()
        cand.missing_unit_flag = False
    if reviewed_temporal_status is not None:
        if reviewed_temporal_status not in ("current_confirmed", "archived_2025", "historical_unconfirmed"):
            raise EvidenceActivationError(f"Invalid temporal_status '{reviewed_temporal_status}'.")
        cand.temporal_status = reviewed_temporal_status
    if evidence_tier is not None:
        if evidence_tier not in ("tier_1", "tier_2", "tier_3"):
            raise EvidenceActivationError(f"Invalid evidence_tier '{evidence_tier}'.")
        cand.evidence_tier = evidence_tier

    now = datetime.utcnow()
    prev_status = cand.review_status

    if act == "reject":
        cand.review_status = "rejected"
        cand.reviewed_by = reviewer_id
        cand.reviewed_at = now
        cand.review_notes = reason.strip()
        db.add(
            EvidenceReviewAuditModel(
                candidate_id=cand.id,
                previous_status=prev_status,
                new_status="rejected",
                actor_id=reviewer_id,
                actor_email=reviewer_email,
                comment=reason.strip(),
            )
        )
        db.commit()
        return {"candidate_id": cand.id, "review_status": "rejected", "promoted_fact_id": None}

    if act == "request_correction":
        cand.review_status = "extracted"
        cand.reviewed_by = reviewer_id
        cand.reviewed_at = now
        cand.review_notes = f"Correction requested: {reason.strip()}"
        db.add(
            EvidenceReviewAuditModel(
                candidate_id=cand.id,
                previous_status=prev_status,
                new_status="extracted",
                actor_id=reviewer_id,
                actor_email=reviewer_email,
                comment=f"Correction requested: {reason.strip()}",
            )
        )
        db.commit()
        return {"candidate_id": cand.id, "review_status": "extracted", "promoted_fact_id": None}

    # --- Approval Validation Gates ---
    if src is None:
        raise EvidenceActivationError("Cannot approve candidate without a registered official source.")
    lic_ok, lic_msg = check_source_licence_eligibility(src, deployment_usage_mode=deployment_usage_mode)
    if not lic_ok:
        raise EvidenceActivationError(lic_msg)

    if not (cand.page_or_table_ref or "").strip() or not (cand.supporting_passage or "").strip():
        raise EvidenceActivationError("Approval requires non-empty page_or_table_ref and verbatim supporting_passage.")

    if not cand.canonical_crop_code or cand.canonical_crop_code not in CANONICAL_CROP_BY_CODE or cand.ambiguous_crop_flag:
        raise EvidenceActivationError("Approval requires an unambiguous canonical crop identity.")

    ftype = cand.candidate_fact_type or "general_advice"
    eff_tier = cand.evidence_tier or "tier_2"
    if is_hard_constraint and eff_tier != "tier_1":
        raise EvidenceActivationError(
            f"Evidence tier hierarchy violation: only Tier 1 official facts may establish hard constraints (got '{eff_tier}')."
        )

    eff_val = cand.extracted_value_normalized or cand.extracted_value_raw or cand.supporting_passage
    if ftype in _QUANTITATIVE_REQUIRE_UNIT and any(ch.isdigit() for ch in str(eff_val)) and not (cand.extracted_unit or "").strip():
        raise EvidenceActivationError(
            f"Quantitative fact type '{ftype}' with numeric value requires an explicit verified unit before approval."
        )

    # Geographic scope check: preserve exact district / source region / zone without silent statewide extrapolation
    if not (cand.agro_climatic_zone_code or cand.district_applicability or cand.geography_original):
        raise EvidenceActivationError("Approval requires verified geographical applicability (zone, district, or explicit source scope).")

    if cand.agro_climatic_zone_code:
        geo_scope = "agro_climatic_zone"
        dist_name = None
    elif cand.district_applicability:
        geo_scope = "district"
        # Pick primary district or comma-joined Vidarbha list carefully
        dist_name = cand.district_applicability.split(",")[0].strip() if "," not in cand.district_applicability else cand.district_applicability
    else:
        geo_scope = "agro_climatic_zone"
        dist_name = cand.geography_original

    p3_temp_status = (
        "current"
        if cand.temporal_status == "current_confirmed"
        else ("archived_2025" if cand.temporal_status == "archived_2025" else "historical_unconfirmed")
    )

    cand.review_status = "approved"
    cand.reviewed_by = reviewer_id
    cand.reviewed_at = now
    cand.review_notes = reason.strip()

    promoted_fact_id: Optional[str] = None
    promoted_variety_id: Optional[str] = None
    promoted_rotation_id: Optional[str] = None
    ev_cat = getattr(cand, "evidence_category", "baseline_recommendation") or "baseline_recommendation"

    # ICAR-CRIDA contingency recommendations MUST stay isolated from normal-season Phase 3/4 suitability rules.
    if ev_cat == "contingency_plan":
        pass
    elif ftype == "variety" and cand.variety:
        v_code = f"{cand.canonical_crop_code}_{cand.variety.strip().lower().replace(' ', '_')}"[:80]
        existing_v = (
            db.query(CropVarietyModel)
            .filter(
                CropVarietyModel.canonical_crop_code == cand.canonical_crop_code,
                CropVarietyModel.variety_code == v_code,
            )
            .first()
        )
        if existing_v is None:
            v_row = CropVarietyModel(
                id=str(uuid.uuid4()),
                canonical_crop_code=cand.canonical_crop_code,
                variety_code=v_code,
                variety_name=cand.variety.strip(),
                releasing_institution=doc.publisher_institution if doc else src.publisher,
                agro_climatic_zone_code=cand.agro_climatic_zone_code,
                district_applicability=cand.district_applicability,
                season_code=cand.season.lower() if cand.season else None,
                source_id=src.source_key,
                dataset_version_id=cand.dataset_version_id,
                evidence_candidate_id=cand.id,
                page_or_table_ref=cand.page_or_table_ref,
                evidence_tier=eff_tier,
                review_status="approved",
                reviewed_by=reviewer_id,
                reviewed_at=now,
            )
            db.add(v_row)
            db.flush()
            promoted_variety_id = v_row.id
        else:
            promoted_variety_id = existing_v.id
        cand.promoted_variety_id = promoted_variety_id
    elif ftype == "rotation_intercropping":
        # Store as rotation fact or general note if companion crop wasn't explicitly isolated
        comp_code = resolve_canonical_crop_id(str(eff_val), db=db) or cand.canonical_crop_code
        r_row = CropRotationIntercroppingModel(
            id=str(uuid.uuid4()),
            relationship_type="rotation_preceding",
            primary_crop_code=cand.canonical_crop_code,
            companion_or_previous_crop_code=comp_code,
            compatibility_status="scientifically_supported",
            agro_climatic_zone_code=cand.agro_climatic_zone_code,
            season_code=cand.season.lower() if cand.season else None,
            source_id=src.source_key,
            page_or_table_ref=cand.page_or_table_ref,
            evidence_tier=eff_tier,
            review_status="approved",
            reviewed_by=reviewer_id,
            reviewed_at=now,
            notes=f"{eff_val} ({cand.page_or_table_ref})",
        )
        db.add(r_row)
        db.flush()
        promoted_rotation_id = r_row.id
        cand.promoted_rotation_id = promoted_rotation_id
    elif ftype in _FACT_TYPE_TO_P3_DIM:
        dim, pkey = _FACT_TYPE_TO_P3_DIM[ftype]
        structured: Optional[Dict[str, Any]] = None
        if ftype == "season_sowing":
            s_code = (cand.season or cand.sowing_window or "kharif").lower()
            structured = {"allowed_seasons": [s_code]}
        # If multiple Vidarbha districts apply, create operational district facts so each Vidarbha district matches Phase 4 strictly
        target_districts = list(cand.vidarbha_districts_json) if cand.vidarbha_districts_json else ([dist_name] if geo_scope == "district" and dist_name else [None])
        first_fact_id = None
        for d_target in target_districts:
            f_row = CropKnowledgeFactModel(
                id=str(uuid.uuid4()),
                canonical_crop_code=cand.canonical_crop_code,
                dimension=dim,
                parameter_key=pkey,
                value_raw=str(cand.extracted_value_raw or eff_val),
                unit_raw=cand.extracted_unit,
                value_normalized=str(eff_val),
                unit_normalized=cand.extracted_unit,
                structured_value_json=structured,
                source_id=src.source_key,
                dataset_version_id=cand.dataset_version_id,
                evidence_candidate_id=cand.id,
                page_or_table_ref=cand.page_or_table_ref,
                supporting_passage=cand.supporting_passage,
                geographic_scope="district" if d_target else geo_scope,
                agro_climatic_zone_code=cand.agro_climatic_zone_code,
                district_name=d_target,
                season_code=cand.season.lower() if cand.season else None,
                applicable_year=cand.applicable_year,
                temporal_status=p3_temp_status,
                evidence_tier=eff_tier,
                is_hard_constraint=bool(is_hard_constraint and eff_tier == "tier_1"),
                review_status="approved",
                reviewed_by=reviewer_id,
                reviewed_at=now,
                review_notes=reason.strip(),
            )
            db.add(f_row)
            db.flush()
            if first_fact_id is None:
                first_fact_id = f_row.id
            db.add(
                CropKnowledgeAuditModel(
                    entity_type="fact",
                    entity_id=f_row.id,
                    previous_status="pending_review",
                    new_status="approved",
                    actor_id=reviewer_id,
                    actor_email=reviewer_email,
                    comment=f"Promoted from candidate {cand.id}: {reason.strip()}",
                )
            )
        promoted_fact_id = first_fact_id
        cand.promoted_fact_id = promoted_fact_id

    db.add(
        EvidenceReviewAuditModel(
            candidate_id=cand.id,
            previous_status=prev_status,
            new_status="approved",
            actor_id=reviewer_id,
            actor_email=reviewer_email,
            comment=reason.strip(),
            snapshot_json={
                "canonical_crop_code": cand.canonical_crop_code,
                "candidate_fact_type": ftype,
                "evidence_category": ev_cat,
                "contingency_isolated": ev_cat == "contingency_plan",
                "evidence_tier": eff_tier,
                "temporal_status": p3_temp_status,
                "promoted_fact_id": promoted_fact_id,
                "promoted_variety_id": promoted_variety_id,
                "promoted_rotation_id": promoted_rotation_id,
            },
        )
    )
    db.commit()
    return {
        "candidate_id": cand.id,
        "review_status": "approved",
        "evidence_category": ev_cat,
        "contingency_isolated": ev_cat == "contingency_plan",
        "temporal_status": p3_temp_status,
        "promoted_fact_id": promoted_fact_id,
        "promoted_variety_id": promoted_variety_id,
        "promoted_rotation_id": promoted_rotation_id,
    }


def compute_activation_readiness(
    db: Session,
    *,
    zone_code: Optional[str] = None,
    district: Optional[str] = None,
    target_year: int = 2026,
) -> Dict[str, Any]:
    """Check crop-level and geography-level completeness directly against Phase 4 minimum evidence gate."""
    ensure_unified_catalogue_seeded(db)
    seed_official_evidence_sources(db)

    sources = db.query(DataSourceRegistryModel).all()
    facts = db.query(CropKnowledgeFactModel).all()
    cands = db.query(AgriculturalEvidenceCandidateModel).all()

    licensing_blockers = [
        {
            "source_key": s.source_key,
            "source_name": s.source_name,
            "licence_status": s.licence_status,
            "source_url": s.source_url,
        }
        for s in sources
        if not check_source_licence_eligibility(s)[0]
    ]

    crops_summary: List[Dict[str, Any]] = []
    eligible_count = 0

    for spec in MAHARASHTRA_CANONICAL_CROPS:
        code = spec.canonical_code
        c_facts = [f for f in facts if f.canonical_crop_code == code and f.review_status == "approved"]
        c_cands = [c for c in cands if c.canonical_crop_code == code]

        if zone_code:
            z_up = zone_code.strip().upper()
            c_facts = [f for f in c_facts if f.geographic_scope == "state" or f.agro_climatic_zone_code == z_up]
        if district:
            d_low = district.strip().lower()
            c_facts = [
                f
                for f in c_facts
                if f.geographic_scope == "state" or (f.district_name and f.district_name.lower() == d_low)
            ]

        active_facts = []
        archived_or_stale_count = 0
        for f in c_facts:
            tst = getattr(f, "temporal_status", "current") or "current"
            ayr = getattr(f, "applicable_year", None)
            if tst == "historical_unconfirmed" or (tst == "archived_2025" and target_year > (ayr or 2025)):
                archived_or_stale_count += 1
                continue
            active_facts.append(f)

        active_tier12 = [f for f in active_facts if f.evidence_tier in ("tier_1", "tier_2")]
        dims_present = {f.dimension for f in active_tier12}
        has_season = "season_sowing" in dims_present
        scw_count = sum(1 for d in ("soil", "climate", "water_irrigation") if d in dims_present)
        has_geo = any(
            (f.geographic_scope == "state" or f.agro_climatic_zone_code or f.district_name)
            for f in active_tier12
        )
        passes_phase4_gate = bool(has_season and scw_count >= 2 and has_geo)
        if passes_phase4_gate:
            eligible_count += 1

        missing_dims = [d for d in ("season_sowing", "soil", "climate", "water_irrigation") if d not in dims_present]
        pending_cnt = sum(1 for c in c_cands if c.review_status in ("imported", "extracted", "pending_review"))

        crops_summary.append(
            {
                "canonical_crop_code": code,
                "english_name": spec.english_name,
                "category": spec.category,
                "is_priority_cohort": code in PRIORITY_CROP_COHORT,
                "is_vidarbha_batch1_priority": code in VIDARBHA_BATCH1_PRIORITY_CROPS,
                "catalogue_status": "registered",
                "passes_phase4_gate": passes_phase4_gate,
                "approved_active_facts_count": len(active_facts),
                "pending_candidates_count": pending_cnt,
                "contingency_candidates_count": sum(1 for c in c_cands if getattr(c, "evidence_category", None) == "contingency_plan"),
                "archived_or_stale_count": archived_or_stale_count,
                "covered_dimensions": sorted(dims_present),
                "missing_dimensions": missing_dims,
            }
        )

    contingency_total = sum(1 for c in cands if getattr(c, "evidence_category", None) == "contingency_plan")
    source_ingestion_statuses = [
        {
            "source_key": s.source_key,
            "source_name": s.source_name,
            "language_code": getattr(s, "language_code", "en") or "en",
            "ingestion_status": s.ingestion_status,
            "access_status": s.access_status,
            "licence_status": s.licence_status,
            "last_ingestion_error": getattr(s, "last_ingestion_error", None),
            "last_attempted_at": s.last_attempted_at.isoformat() if getattr(s, "last_attempted_at", None) else None,
            "last_succeeded_at": s.last_succeeded_at.isoformat() if getattr(s, "last_succeeded_at", None) else None,
        }
        for s in sources
    ]

    return {
        "filters": {"zone_code": zone_code, "district": district, "target_year": target_year},
        "total_canonical_crops": len(crops_summary),
        "crops_passing_phase4_gate": eligible_count,
        "crops_with_insufficient_evidence": len(crops_summary) - eligible_count,
        "priority_cohort": [c for c in crops_summary if c["is_priority_cohort"]],
        "vidarbha_batch1_cohort": [c for c in crops_summary if c["is_vidarbha_batch1_priority"]],
        "all_crops": crops_summary,
        "licensing_blockers": licensing_blockers,
        "contingency_candidates_count": contingency_total,
        "source_ingestion_statuses": source_ingestion_statuses,
        "vidarbha_districts_supported": list(VIDARBHA_DISTRICTS),
    }
