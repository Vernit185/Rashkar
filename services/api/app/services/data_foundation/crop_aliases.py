"""Canonical crop identities and Marathi/Hindi/English alias resolution with explicit ambiguity review."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.data_foundation import (
    CanonicalCropIdentityModel,
    CropAliasMappingModel,
)


@dataclass(frozen=True)
class CanonicalCropSeed:
    canonical_code: str
    english_name: str
    scientific_name: Optional[str]
    category: str
    crop_catalog_id: Optional[str]
    aliases: Tuple[Tuple[str, str, str], ...]  # (raw_name, language: en|mr|hi, script: latin|devanagari)


CANONICAL_CROP_SEEDS: Tuple[CanonicalCropSeed, ...] = (
    CanonicalCropSeed(
        "pigeon_pea",
        "Pigeon Pea (Tur / Arhar)",
        "Cajanus cajan",
        "Pulse",
        "pigeon_pea",
        (
            ("Arhar/Tur", "en", "latin"),
            ("Arhar", "en", "latin"),
            ("Tur", "mr", "latin"),
            ("Pigeon Pea", "en", "latin"),
            ("तूर", "mr", "devanagari"),
            ("तुरी", "mr", "devanagari"),
            ("अरहर", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "bajra",
        "Pearl Millet (Bajra)",
        "Pennisetum glaucum",
        "Cereal",
        "bajra",
        (
            ("Bajra", "en", "latin"),
            ("Pearl Millet", "en", "latin"),
            ("बाजरी", "mr", "devanagari"),
            ("बाजरा", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "banana",
        "Banana",
        "Musa paradisiaca",
        "Horticulture",
        None,
        (("Banana", "en", "latin"), ("केळी", "mr", "devanagari"), ("केला", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "castor_seed",
        "Castor Seed",
        "Ricinus communis",
        "Oilseed",
        None,
        (("Castor seed", "en", "latin"), ("एरंडी", "mr", "devanagari"), ("अरंडी", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "cotton",
        "Cotton",
        "Gossypium hirsutum",
        "Fiber",
        "cotton",
        (
            ("Cotton(lint)", "en", "latin"),
            ("Cotton", "en", "latin"),
            ("कापूस", "mr", "devanagari"),
            ("कपास", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "chickpea",
        "Chickpea (Gram)",
        "Cicer arietinum",
        "Pulse",
        "gram",
        (
            ("Gram", "en", "latin"),
            ("Chickpea", "en", "latin"),
            ("हरभरा", "mr", "devanagari"),
            ("चना", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "groundnut",
        "Groundnut",
        "Arachis hypogaea",
        "Oilseed",
        "groundnut",
        (
            ("Groundnut", "en", "latin"),
            ("Peanut", "en", "latin"),
            ("भुईमूग", "mr", "devanagari"),
            ("मूंगफली", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "sorghum",
        "Sorghum (Jowar)",
        "Sorghum bicolor",
        "Cereal",
        "sorghum",
        (
            ("Jowar", "en", "latin"),
            ("Sorghum", "en", "latin"),
            ("ज्वारी", "mr", "devanagari"),
            ("ज्वार", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "linseed",
        "Linseed",
        "Linum usitatissimum",
        "Oilseed",
        None,
        (("Linseed", "en", "latin"), ("जवस", "mr", "devanagari"), ("अलसी", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "maize",
        "Maize",
        "Zea mays",
        "Cereal",
        "maize",
        (("Maize", "en", "latin"), ("मका", "mr", "devanagari"), ("मक्का", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "green_gram",
        "Green Gram (Moong)",
        "Vigna radiata",
        "Pulse",
        None,
        (
            ("Moong(Green Gram)", "en", "latin"),
            ("Moong", "en", "latin"),
            ("Green Gram", "en", "latin"),
            ("मूग", "mr", "devanagari"),
            ("मूंग", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "niger_seed",
        "Niger Seed",
        "Guizotia abyssinica",
        "Oilseed",
        None,
        (("Niger seed", "en", "latin"), ("कारळे", "mr", "devanagari"), ("रामतिल", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "onion",
        "Onion",
        "Allium cepa",
        "Horticulture",
        "onion",
        (("Onion", "en", "latin"), ("कांदा", "mr", "devanagari"), ("प्याज", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "finger_millet",
        "Finger Millet (Ragi / Nachani)",
        "Eleusine coracana",
        "Cereal",
        None,
        (
            ("Ragi", "en", "latin"),
            ("Nachani", "mr", "latin"),
            ("नाचणी", "mr", "devanagari"),
            ("रागी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "rapeseed_mustard",
        "Rapeseed & Mustard",
        "Brassica juncea",
        "Oilseed",
        None,
        (
            ("Rapeseed &Mustard", "en", "latin"),
            ("Mustard", "en", "latin"),
            ("मोहरी", "mr", "devanagari"),
            ("सरसों", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "rice",
        "Rice (Paddy)",
        "Oryza sativa",
        "Cereal",
        "rice",
        (
            ("Rice", "en", "latin"),
            ("Paddy", "en", "latin"),
            ("भात", "mr", "devanagari"),
            ("तांदूळ", "mr", "devanagari"),
            ("धान", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "safflower",
        "Safflower",
        "Carthamus tinctorius",
        "Oilseed",
        None,
        (("Safflower", "en", "latin"), ("करडई", "mr", "devanagari"), ("कुसुम", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "sesame",
        "Sesamum (Til)",
        "Sesamum indicum",
        "Oilseed",
        None,
        (("Sesamum", "en", "latin"), ("तीळ", "mr", "devanagari"), ("तिल", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "soybean",
        "Soybean",
        "Glycine max",
        "Oilseed",
        "soybean",
        (
            ("Soyabean", "en", "latin"),
            ("Soybean", "en", "latin"),
            ("सोयाबीन", "mr", "devanagari"),
            ("सोयाबीन", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSeed(
        "sugarcane",
        "Sugarcane",
        "Saccharum officinarum",
        "Cash Crop",
        "sugarcane",
        (("Sugarcane", "en", "latin"), ("ऊस", "mr", "devanagari"), ("गन्ना", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "sunflower",
        "Sunflower",
        "Helianthus annuus",
        "Oilseed",
        None,
        (("Sunflower", "en", "latin"), ("सूर्यफूल", "mr", "devanagari"), ("सूरजमुखी", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "tobacco",
        "Tobacco",
        "Nicotiana tabacum",
        "Cash Crop",
        None,
        (("Tobacco", "en", "latin"), ("तंबाखू", "mr", "devanagari"), ("तंबाकू", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "black_gram",
        "Black Gram (Urad)",
        "Vigna mungo",
        "Pulse",
        None,
        (("Urad", "en", "latin"), ("उडीद", "mr", "devanagari"), ("उड़द", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "wheat",
        "Wheat",
        "Triticum aestivum",
        "Cereal",
        "wheat",
        (("Wheat", "en", "latin"), ("गहू", "mr", "devanagari"), ("गेहूं", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "pomegranate",
        "Pomegranate",
        "Punica granatum",
        "Horticulture",
        "pomegranate",
        (("Pomegranate", "en", "latin"), ("डाळिंब", "mr", "devanagari"), ("अनार", "hi", "devanagari")),
    ),
    CanonicalCropSeed(
        "grapes",
        "Grapes",
        "Vitis vinifera",
        "Horticulture",
        "grapes",
        (("Grapes", "en", "latin"), ("द्राक्षे", "mr", "devanagari"), ("अंगूर", "hi", "devanagari")),
    ),
)

# Aggregate or ambiguous labels that MUST NOT be auto-merged into a single canonical crop
EXPLICIT_AMBIGUOUS_ALIASES: Dict[str, List[str]] = {
    "other kharif pulses": ["pigeon_pea", "green_gram", "black_gram"],
    "other rabi pulses": ["chickpea"],
    "other summer pulses": ["green_gram", "black_gram"],
    "other cereals": ["sorghum", "bajra", "maize", "wheat", "rice", "finger_millet"],
    "small millets": ["finger_millet"],
    "other oilseeds": ["soybean", "groundnut", "safflower", "sunflower", "sesame", "linseed", "niger_seed", "castor_seed"],
    "dal": ["pigeon_pea", "chickpea", "green_gram", "black_gram"],
    "millet": ["bajra", "sorghum", "finger_millet"],
}


def normalize_crop_name(raw_name: str) -> str:
    text = unicodedata.normalize("NFKC", raw_name or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def detect_script_and_language(raw_name: str, language_hint: Optional[str] = None) -> Tuple[str, str]:
    has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in (raw_name or ""))
    script = "devanagari" if has_devanagari else "latin"
    if language_hint in ("en", "mr", "hi"):
        return language_hint, script
    return ("mr" if has_devanagari else "en"), script


def ensure_canonical_crops_seeded(db: Session) -> int:
    """Idempotently seed canonical crop identities and verified Marathi/Hindi/English aliases."""
    created = 0
    code_to_model: Dict[str, CanonicalCropIdentityModel] = {
        row.canonical_code: row for row in db.query(CanonicalCropIdentityModel).all()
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
                is_active=True,
            )
            db.add(crop_row)
            db.flush()
            code_to_model[seed.canonical_code] = crop_row
            created += 1

        for raw_alias, lang, script in seed.aliases:
            norm = normalize_crop_name(raw_alias)
            existing_alias = (
                db.query(CropAliasMappingModel)
                .filter(
                    CropAliasMappingModel.normalized_name == norm,
                    CropAliasMappingModel.language == lang,
                )
                .first()
            )
            if existing_alias is None:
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
        existing = (
            db.query(CropAliasMappingModel)
            .filter(
                CropAliasMappingModel.normalized_name == norm,
                CropAliasMappingModel.language == "en",
            )
            .first()
        )
        if existing is None:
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

    # First check explicit ambiguous/aggregate alias table
    if norm in EXPLICIT_AMBIGUOUS_ALIASES:
        return {
            "canonical_crop_code": None,
            "status": "ambiguous_review_required",
            "candidates": list(EXPLICIT_AMBIGUOUS_ALIASES[norm]),
        }

    # Exact language + normalized match first, then cross-language approved exact match
    matches = (
        db.query(CropAliasMappingModel)
        .filter(CropAliasMappingModel.normalized_name == norm)
        .all()
    )
    if not matches:
        # Also allow exact canonical_code match if already canonicalized
        direct = (
            db.query(CanonicalCropIdentityModel)
            .filter(CanonicalCropIdentityModel.canonical_code == norm)
            .first()
        )
        if direct:
            return {"canonical_crop_code": direct.canonical_code, "status": "mapped", "candidates": []}

        # Register as unmapped / review-needed without guessing or merging similar names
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

    # Ambiguous or rejected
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
