"""Canonical crop identities and Marathi/Hindi/English alias resolution backed by the unified Phase 3 registry."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.data_foundation import (
    CanonicalCropIdentityModel,
    CropAliasMappingModel,
)
from cropnet.services.api.app.services.crop_knowledge.canonical_registry import (
    CANONICAL_CROP_SEEDS,
    EXPLICIT_AMBIGUOUS_ALIASES,
    normalize_crop_name,
)


def detect_script_and_language(raw_name: str, language_hint: Optional[str] = None) -> Tuple[str, str]:
    has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in (raw_name or ""))
    script = "devanagari" if has_devanagari else "latin"
    if language_hint in ("en", "mr", "hi"):
        return language_hint, script
    return ("mr" if has_devanagari else "en"), script


def ensure_canonical_crops_seeded(db: Session) -> int:
    """Idempotently seed all authoritative Maharashtra canonical crop identities and verified aliases."""
    created = 0
    code_to_model: Dict[str, CanonicalCropIdentityModel] = {
        row.canonical_code: row for row in db.query(CanonicalCropIdentityModel).all()
    }
    seen_aliases = {
        (row.normalized_name, row.language)
        for row in db.query(
            CropAliasMappingModel.normalized_name,
            CropAliasMappingModel.language,
        ).all()
    }

    for seed in CANONICAL_CROP_SEEDS:
        crop_row = code_to_model.get(seed.canonical_code)
        if crop_row is None:
            crop_row = CanonicalCropIdentityModel(
                canonical_code=seed.canonical_code,
                english_name=seed.english_name,
                scientific_name=seed.scientific_name,
                crop_catalog_id=seed.crop_catalog_id,
                category=seed.category,
                cycle_type=seed.cycle_type,
                is_active=True,
            )
            db.add(crop_row)
            db.flush()
            code_to_model[seed.canonical_code] = crop_row
            created += 1
        else:
            if not getattr(crop_row, "cycle_type", None):
                crop_row.cycle_type = seed.cycle_type
            if not crop_row.category:
                crop_row.category = seed.category

        # Ensure English, Marathi, Hindi, legacy IDs, and explicit aliases are all registered
        all_aliases = list(seed.aliases)
        for leg in seed.legacy_ids:
            all_aliases.append((leg, "en", "latin"))
        if seed.marathi_name:
            all_aliases.append((seed.marathi_name, "mr", "devanagari"))
        if seed.hindi_name:
            all_aliases.append((seed.hindi_name, "hi", "devanagari"))

        for raw_alias, lang, script in all_aliases:
            norm = normalize_crop_name(raw_alias)
            if not norm or norm in EXPLICIT_AMBIGUOUS_ALIASES:
                continue
            key = (norm, lang)
            if key not in seen_aliases:
                seen_aliases.add(key)
                db.add(
                    CropAliasMappingModel(
                        canonical_crop_id=crop_row.id,
                        raw_name=raw_alias,
                        normalized_name=norm,
                        language=lang,
                        script=script,
                        mapping_status="approved",
                        reviewed_by="system_canonical_seed",
                        reviewed_at=datetime.utcnow(),
                    )
                )

    for amb_raw, candidates in EXPLICIT_AMBIGUOUS_ALIASES.items():
        norm = normalize_crop_name(amb_raw)
        key = (norm, "en")
        if norm and key not in seen_aliases:
            seen_aliases.add(key)
            db.add(
                CropAliasMappingModel(
                    canonical_crop_id=None,
                    raw_name=amb_raw,
                    normalized_name=norm,
                    language="en",
                    script="latin",
                    mapping_status="ambiguous_review_required",
                    candidate_crop_codes_json=candidates,
                    notes="Aggregate or multi-crop alias; must not be merged without explicit reviewer mapping.",
                )
            )

    db.commit()
    return created


def resolve_crop_alias(
    db: Session,
    raw_name: Optional[str],
    *,
    language_hint: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve raw crop name strictly using verified/approved alias mappings without fuzzy auto-merging."""
    if not raw_name or not raw_name.strip():
        return {"canonical_crop_code": None, "status": "unmapped", "candidates": []}

    norm = normalize_crop_name(raw_name)
    lang, script = detect_script_and_language(raw_name, language_hint)

    if norm in EXPLICIT_AMBIGUOUS_ALIASES:
        return {
            "canonical_crop_code": None,
            "status": "ambiguous_review_required",
            "candidates": list(EXPLICIT_AMBIGUOUS_ALIASES[norm]),
        }

    matches = (
        db.query(CropAliasMappingModel)
        .filter(CropAliasMappingModel.normalized_name == norm)
        .all()
    )
    if not matches:
        direct = (
            db.query(CanonicalCropIdentityModel)
            .filter(CanonicalCropIdentityModel.canonical_code == norm)
            .first()
        )
        if direct:
            return {"canonical_crop_code": direct.canonical_code, "status": "mapped", "candidates": []}

        db.add(
            CropAliasMappingModel(
                canonical_crop_id=None,
                raw_name=raw_name.strip(),
                normalized_name=norm,
                language=lang,
                script=script,
                mapping_status="ambiguous_review_required",
                candidate_crop_codes_json=[],
                notes="Unrecognized crop name encountered during ingestion; requires reviewer mapping.",
            )
        )
        db.flush()
        return {"canonical_crop_code": None, "status": "unmapped", "candidates": []}

    approved_ids = {m.canonical_crop_id for m in matches if m.mapping_status == "approved" and m.canonical_crop_id}
    if len(approved_ids) == 1:
        cid = next(iter(approved_ids))
        crop = db.query(CanonicalCropIdentityModel).filter(CanonicalCropIdentityModel.id == cid).first()
        if crop:
            return {"canonical_crop_code": crop.canonical_code, "status": "mapped", "candidates": []}

    candidates: List[str] = []
    for m in matches:
        if m.candidate_crop_codes_json:
            candidates.extend(m.candidate_crop_codes_json)
        elif m.canonical_crop_id:
            c = db.query(CanonicalCropIdentityModel).filter(CanonicalCropIdentityModel.id == m.canonical_crop_id).first()
            if c:
                candidates.append(c.canonical_code)

    return {
        "canonical_crop_code": None,
        "status": "ambiguous_review_required",
        "candidates": sorted(set(candidates)),
    }
