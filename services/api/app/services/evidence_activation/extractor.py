"""Page-aware PDF, HTML, and OCR-fallback agronomic evidence extractor preserving exact provenance."""

from __future__ import annotations

import hashlib
import io
import logging
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

import pypdf
from PIL import Image

from cropnet.services.api.app.services.data_foundation.adapters import AdapterValidationError
from cropnet.services.api.app.services.data_foundation.crop_aliases import (
    ensure_canonical_crops_seeded,
    resolve_crop_alias,
)
from cropnet.services.api.app.services.evidence_activation.sources_catalog import (
    PDKV_SOURCE_ZONES,
    SOURCE_DEFINED_REGIONS,
    VIDARBHA_DISTRICTS,
)
from cropnet.services.api.app.services.geospatial.constants import AGRO_CLIMATIC_ZONE_BY_CODE
from cropnet.services.api.app.services.soil_ocr.ollama_client import (
    OCRProviderUnavailableResponse,
    OllamaOCRClient,
)

logger = logging.getLogger(__name__)

EXTRACTOR_VERSION = "evidence_activation_extractor_v1.0"

_QUANTITATIVE_FACT_TYPES = {"soil", "climate", "water_irrigation", "duration", "seed_rate", "spacing"}
_UNIT_REGEX = re.compile(
    r"(\b(?:kg/ha|q/ha|t/ha|days|cm|m|mm|dS/m|mg/L|meq/L|°C|degC|%|pH)\b(?:\s*x\s*\d+(?:\.\d+)?\s*(?:cm|m))?)",
    re.IGNORECASE,
)


@dataclass
class ExtractedDocumentResult:
    page_count: int
    pages: List[Dict[str, Any]]
    ocr_pages_count: int
    ocr_unavailable_pages: List[int]
    candidates: List[Dict[str, Any]]
    warnings: List[str]


class _StructuredHtmlExtractor(HTMLParser):
    """Extract readable headings, list items, table cells, and paragraphs from HTML pages without executing scripts."""

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._current_parts: List[str] = []
        self._blocks: List[Dict[str, str]] = []
        self._active_tag = ""

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tl = tag.lower()
        if tl in ("script", "style", "noscript"):
            self._skip_depth += 1
            return
        if self._skip_depth == 0 and tl in ("h1", "h2", "h3", "h4", "p", "li", "tr", "div"):
            self._flush()
            self._active_tag = tl

    def handle_endtag(self, tag: str) -> None:
        tl = tag.lower()
        if tl in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth == 0 and tl in ("h1", "h2", "h3", "h4", "p", "li", "tr"):
            self._flush()
            self._active_tag = ""

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            cleaned = re.sub(r"\s+", " ", data)
            if cleaned.strip():
                self._current_parts.append(cleaned.strip())

    def _flush(self) -> None:
        text = " ".join(self._current_parts).strip()
        self._current_parts = []
        if text:
            self._blocks.append({"tag": self._active_tag or "p", "text": text})

    def get_blocks(self) -> List[Dict[str, str]]:
        self._flush()
        return self._blocks


_CROP_PROSE_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\b(?:cotton|bt\s*cotton)\b|कापूस", "cotton"),
    (r"\b(?:soybean|soyabean)\b|सोयाबीन", "soybean"),
    (r"\b(?:pigeonpea|pigeon\s*pea|tur|arhar|red\s*gram|redgram)\b|तूर", "pigeon_pea"),
    (r"\b(?:sorghum|jowar)\b|ज्वारी", "sorghum"),
    (r"\b(?:chickpea|bengal\s*gram|gram|chana)\b|हरभरा", "chickpea"),
    (r"\b(?:rice|paddy)\b|भात", "rice"),
    (r"\b(?:maize|corn)\b|मका", "maize"),
    (r"\b(?:safflower|kardi)\b|करडई", "safflower"),
    (r"\b(?:bajra|pearl\s*millet)\b|बाजरी", "bajra"),
    (r"\b(?:ragi|finger\s*millet)\b|नाचणी", "ragi"),
)

_CONTINGENCY_TRIGGERS = (
    "contingency",
    "delayed monsoon",
    "delayed onset",
    "late onset",
    "dry spell",
    "mid-season drought",
    "terminal drought",
    "early withdrawal",
    "waterlogging",
    "excess rain",
    "heavy rainfall",
    "in-situ moisture conservation",
    "life saving irrigation",
)


def _detect_vidarbha_districts(text: str) -> List[str]:
    found: List[str] = []
    lower = (text or "").lower()
    for d in VIDARBHA_DISTRICTS:
        patterns = [rf"\b{re.escape(d.lower())}\b"]
        if d == "Buldana":
            patterns.append(r"\bbuldhana\b")
        if any(re.search(pat, lower) for pat in patterns):
            if d not in found:
                found.append(d)
    return found


def _detect_pdkv_source_zone(text: str) -> Optional[str]:
    lower = (text or "").lower()
    for z in sorted(PDKV_SOURCE_ZONES, key=len, reverse=True):
        if z.lower() in lower:
            return z
    return None


def _detect_source_region(text: str) -> Optional[str]:
    lower = (text or "").lower()
    pdkv_z = _detect_pdkv_source_zone(text)
    if pdkv_z:
        return pdkv_z
    for reg in sorted(SOURCE_DEFINED_REGIONS, key=len, reverse=True):
        if reg.lower().split("/")[0].strip() in lower:
            return reg
    if "vidarbha" in lower or "विदर्भ" in lower:
        return "Vidarbha"
    if "marathwada" in lower or "मराठवाडा" in lower:
        return "Marathwada"
    if "konkan" in lower or "कोकण" in lower:
        return "Konkan"
    if "western maharashtra" in lower:
        return "Western Maharashtra"
    return None


def _detect_taluka_exceptions(text: str) -> Optional[str]:
    m = re.search(
        r"((?:except|excluding|excluded\s+in|only\s+in|confined\s+to)\s+[^\n.;]{5,120}(?:taluka|tahsil|tehsil|zone|parts?)[^\n.;]{0,60})",
        text or "",
        re.IGNORECASE,
    )
    return m.group(1).strip() if m else None


def _detect_language_code(text: str, language_hint: Optional[str] = None) -> str:
    if language_hint in ("en", "mr"):
        return language_hint
    dev_count = sum(1 for ch in (text or "") if "\u0900" <= ch <= "\u097f")
    return "mr" if dev_count >= 5 else "en"


def _detect_evidence_category(text: str, source_key: Optional[str] = None) -> str:
    sk = (source_key or "").lower()
    if "crida" in sk or "contingency" in sk:
        return "contingency_plan"
    low = (text or "").lower()
    if any(tok in low for tok in _CONTINGENCY_TRIGGERS):
        return "contingency_plan"
    return "baseline_recommendation"


def _strict_map_zone(raw_zone: Optional[str]) -> Tuple[Optional[str], str]:
    """Map zone ONLY on exact Phase 1 canonical code or label; never equate Vidarbha/Marathwada/Konkan to ACZ codes."""
    if not raw_zone or not raw_zone.strip():
        return None, "unmapped"
    cleaned = raw_zone.strip()
    upper = cleaned.upper()
    if upper in AGRO_CLIMATIC_ZONE_BY_CODE:
        return upper, "mapped"
    for code, spec in AGRO_CLIMATIC_ZONE_BY_CODE.items():
        if cleaned.lower() in (spec.name.lower(), spec.label.lower()):
            return code, "mapped"
    return None, "unmapped_source_region"


def _detect_third_party_material(text: str, source_key: Optional[str] = None) -> Tuple[bool, Optional[str]]:
    low = (text or "").lower()
    if any(
        tok in low
        for tok in (
            "india meteorological department",
            "indian institute of tropical meteorology",
            "adapted from",
            "source: imd",
            "source: iitm",
            "third-party",
            "courtesy",
        )
    ):
        return True, "Passage references external institutional data/figures (e.g., IMD/IITM/collaborator); verify third-party rights separately."
    if source_key and "icrisat" in source_key.lower() and ("table " in low or "figure " in low or "ndvi" in low):
        return True, "ICRISAT working paper table/figure may incorporate IMD/IITM/ICAR/SAU third-party materials."
    return False, None
def _extract_field_line(block: str, patterns: Tuple[str, ...]) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, block, flags=re.IGNORECASE)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return None


def _extract_unit(raw_val: Optional[str], default_hint: Optional[str] = None) -> Optional[str]:
    if not raw_val:
        return None
    m = _UNIT_REGEX.search(raw_val)
    if m:
        return m.group(1).strip()
    return default_hint


def _split_candidates_from_page(
    db: Any,
    *,
    page_number: int,
    text: str,
    extraction_method: str,
    publication_year: Optional[int],
    default_source_region: Optional[str],
    is_icar_2025: bool = False,
    source_key: Optional[str] = None,
    language_hint: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Extract granular, source-attributed agronomic fact candidates from one page of text."""
    ensure_canonical_crops_seeded(db)
    candidates: List[Dict[str, Any]] = []
    if not text or not text.strip():
        return candidates

    blocks = [b.strip() for b in re.split(r"\n\s*\n+", text) if len(b.strip()) >= 20]
    if not blocks:
        blocks = [text.strip()]

    # Also split long single-newline recommendation documents into numbered/clause/bullet chunks if needed
    refined_blocks: List[str] = []
    for blk in blocks:
        if len(blk) > 1200 and "\n" in blk:
            parts = [
                p.strip()
                for p in re.split(r"\n(?=(?:\d+\.|•|Table\s+\d+|Recommendation|Crop\s*:|पिक\s*:))", blk, flags=re.IGNORECASE)
                if len(p.strip()) >= 20
            ]
            refined_blocks.extend(parts or [blk])
        else:
            refined_blocks.append(blk)

    is_icrisat = bool(source_key and "icrisat" in source_key.lower())
    icrisat_ai_note = (
        "Author-disclosed work in progress (~80% generated using AI-based methods / iSAT); supplementary research contingency context only."
        if is_icrisat
        else None
    )

    # Detect page-level headings/table labels for provenance context
    heading_match = re.search(r"^(?:Table\s+\d+[^\n]*|##?\s*[^\n]+|[A-Z][A-Za-z\s]{4,60}:)", text, re.MULTILINE)
    page_heading = heading_match.group(0).strip() if heading_match else None

    for b_idx, block in enumerate(refined_blocks, start=1):
        crop_raw = _extract_field_line(block, (r"(?:Crop|पिक)\s*[:\-]\s*([^\n;|]+)",))
        variety = _extract_field_line(block, (r"(?:Variet(?:y|ies)|Cultivar|वाण)\s*[:\-]\s*([^\n;|]+)",))
        zone_raw = _extract_field_line(block, (r"(?:Agro[\-\s]?Climatic\s*Zone|Zone|Region)\s*[:\-]\s*([^\n;|]+)",))
        district_raw = _extract_field_line(block, (r"(?:Districts?|Source\s*Applicability|Applicability)\s*[:\-]\s*([^\n;|]+)",))
        season = _extract_field_line(block, (r"(?:Season|हंगाम)\s*[:\-]\s*([^\n;|]+)",))
        sowing_win = _extract_field_line(block, (r"(?:Sowing\s*Window|Planting\s*Time|Sowing\s*Period|पेरणी\s*कालावधी)\s*[:\-]\s*([^\n;|]+)",))
        soil_cond = _extract_field_line(block, (r"(?:Soil(?:\s*Conditions?|\s*Requirements?)?|जमीन)\s*[:\-]\s*([^\n;|]+)",))
        climate_cond = _extract_field_line(block, (r"(?:Climate|Rainfall|Temperature|हवामान|पाऊस)\s*[:\-]\s*([^\n;|]+)",))
        irrigation = _extract_field_line(block, (r"(?:Irrigation|Water(?:\s*Requirement)?|सिंचन|ओलित)\s*[:\-]\s*([^\n;|]+)",))
        duration = _extract_field_line(block, (r"(?:Duration|Maturity|कालावधी)\s*[:\-]\s*([^\n;|]+)",))
        seed_rate = _extract_field_line(block, (r"(?:Seed\s*Rate|बियाणे\s*प्रमाण)\s*[:\-]\s*([^\n;|]+)",))
        spacing = _extract_field_line(block, (r"(?:Spacing|अंतर)\s*[:\-]\s*([^\n;|]+)",))
        nutrient = _extract_field_line(block, (r"(?:Nutrients?|Fertilizer\s*Dose|NPK|खत\s*मात्रा)\s*[:\-]\s*([^\n;|]+)",))
        rotation = _extract_field_line(block, (r"(?:Rotation|Intercropping|पीक\s*फेरपालट|आंतरपीक)\s*[:\-]\s*([^\n;|]+)",))
        protection = _extract_field_line(block, (r"(?:Crop\s*Protection|Plant\s*Protection|Pest\s*Management)\s*[:\-]\s*([^\n;|]+)",))
        general_adv = _extract_field_line(block, (r"(?:General\s*Advis(?:e|ory)|Extension\s*Note)\s*[:\-]\s*([^\n;|]+)",))

        # Prose-level PDKV / ICAR-CRIDA / ICRISAT extraction ONLY when explicit recommendation or agronomic clause exists
        is_prose_rec = bool(
            re.search(
                r"\b(?:recommended|recommendation|spacing|seed\s*rate|npk|variety|varieties|intercrop|contingency|rainfed|sowing|drought\s*tolerant|vulnerable|el\s*ni|शिफारस|वाण|पेरणी|आंतरपीक|बियाणे)\b",
                block,
                re.IGNORECASE,
            )
        )
        if not crop_raw and is_prose_rec:
            for c_pat, c_canon in _CROP_PROSE_PATTERNS:
                if re.search(c_pat, block, re.IGNORECASE):
                    crop_raw = c_canon
                    break

        if crop_raw and is_prose_rec:
            if not spacing:
                m_sp = re.search(r"(\d+\s*[x×]\s*\d+\s*cm)", block, re.IGNORECASE)
                if m_sp:
                    spacing = m_sp.group(1)
            if not seed_rate:
                m_sr = re.search(r"(?:seed\s*rate(?:\s*of)?\s*|बियाणे\s*)(\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?\s*kg/ha)", block, re.IGNORECASE)
                if m_sr:
                    seed_rate = m_sr.group(1)
            if not nutrient:
                m_npk = re.search(r"(\d+\s*:\s*\d+\s*:\s*\d+\s*(?:kg\s*)?NPK(?:/ha)?)", block, re.IGNORECASE)
                if m_npk:
                    nutrient = m_npk.group(1)
            if not variety:
                m_var = re.search(r"\b((?:PKV|AKV|PDKV|ICPL|BSMR|AKG|JS|Phule|Karjat|Sindewahi|AKH|NHH)[\-\s]?[A-Za-z0-9\-]{1,12})\b", block)
                if m_var:
                    variety = m_var.group(1).strip()
            if not rotation:
                m_rot = re.search(r"((?:intercropping|crop\s*rotation|आंतरपीक)[^\n.;]{5,90})", block, re.IGNORECASE)
                if m_rot:
                    rotation = m_rot.group(1).strip()

        table_m = re.search(r"(Table\s+\d+(?:\.\d+)?)", block, re.IGNORECASE)
        page_ref = (
            f"Page {page_number}, {table_m.group(1)}"
            if table_m
            else (f"Page {page_number} ({page_heading[:50]})" if page_heading else f"Page {page_number}, Block {b_idx}")
        )

        # Fallback crop detection ONLY when explicit agronomic field matches canonical crop keyword
        if not crop_raw and any((variety, sowing_win, soil_cond, climate_cond, irrigation, seed_rate, spacing)):
            alias_check = resolve_crop_alias(db, block[:80])
            if alias_check.get("canonical_crop_code"):
                crop_raw = alias_check["canonical_crop_code"]

        if not any((crop_raw, variety, sowing_win, soil_cond, climate_cond, irrigation, duration, seed_rate, spacing, nutrient, rotation, protection, general_adv)):
            continue
        if crop_raw and not any((variety, sowing_win, season, soil_cond, climate_cond, irrigation, duration, seed_rate, spacing, nutrient, rotation, protection, general_adv)):
            if any(tok in block.lower() for tok in ("contingency", "recommend", "शिफारस", "drought", "vulnerable", "resilient", "el ni")):
                general_adv = block[:250].strip()
                if not season and is_icrisat and "kharif" in block.lower():
                    season = "Kharif"

        alias_info = resolve_crop_alias(db, crop_raw) if crop_raw else {"canonical_crop_code": None, "status": "unmapped"}
        canonical_code = alias_info.get("canonical_crop_code")
        ambig_crop = bool(crop_raw and (alias_info.get("status") not in ("mapped", "approved")))

        vidarbha_hits = _detect_vidarbha_districts(f"{district_raw or ''} {block}")
        pdkv_zone = _detect_pdkv_source_zone(f"{zone_raw or ''} {block}")
        geo_orig = pdkv_zone or zone_raw or district_raw or _detect_source_region(block) or default_source_region
        zone_code, zone_status = _strict_map_zone(zone_raw or pdkv_zone)
        taluka_exc = _detect_taluka_exceptions(block)
        lang_code = _detect_language_code(block, language_hint)
        ev_category = "contingency_plan" if is_icrisat else _detect_evidence_category(block, source_key=source_key)
        third_party_flag, third_party_note = _detect_third_party_material(block, source_key=source_key)

        # Preserve explicit Vidarbha district list when ICAR Maharashtra or Vidarbha advisory applies
        if is_icar_2025 and "vidarbha" in (geo_orig or "").lower() and not vidarbha_hits:
            vidarbha_hits = list(VIDARBHA_DISTRICTS)

        district_app = ", ".join(vidarbha_hits) if vidarbha_hits else district_raw
        uncertain_geo = not bool(zone_code or district_app or geo_orig)

        if is_icrisat:
            # Published May 2026 for Kharif 2026 seasonal forecast; historical/archived by Dec 2026
            temp_status = "archived_seasonal"
        elif is_icar_2025 or publication_year == 2025:
            temp_status = "archived_2025"
        else:
            temp_status = "historical_unconfirmed"

        # Emit discrete typed facts so each fact can be independently reviewed & approved
        fact_specs: List[Tuple[str, Optional[str], Optional[str]]] = [
            ("variety", variety, None),
            ("season_sowing", sowing_win or season, None),
            ("soil", soil_cond, "pH" if (soil_cond and "ph" in soil_cond.lower()) else None),
            ("climate", climate_cond, "mm" if (climate_cond and "mm" in climate_cond.lower()) else None),
            ("water_irrigation", irrigation, None),
            ("duration", duration, "days"),
            ("seed_rate", seed_rate, None),
            ("spacing", spacing, None),
            ("nutrient_guidance", nutrient, None),
            ("rotation_intercropping", rotation, None),
            ("crop_protection", protection, None),
            ("general_advice", general_adv, None),
        ]

        for ftype, val_raw, hint_unit in fact_specs:
            if not val_raw:
                continue
            unit = _extract_unit(val_raw, hint_unit if ftype == "duration" and re.search(r"\d", val_raw) else None)
            if ftype == "soil" and val_raw and "ph" in val_raw.lower():
                unit = "pH"
            missing_unit = bool(
                ftype in _QUANTITATIVE_FACT_TYPES
                and re.search(r"\d", val_raw)
                and not unit
            )
            candidates.append(
                {
                    "candidate_fact_type": ftype,
                    "crop_name_raw": crop_raw,
                    "canonical_crop_code": canonical_code,
                    "ambiguous_crop_flag": ambig_crop,
                    "variety": variety if ftype == "variety" else None,
                    "agro_climatic_zone_raw": zone_raw or geo_orig,
                    "agro_climatic_zone_code": zone_code,
                    "zone_mapping_status": zone_status,
                    "geography_original": geo_orig,
                    "district_applicability": district_app,
                    "vidarbha_districts_json": vidarbha_hits or None,
                    "uncertain_geography_flag": uncertain_geo,
                    "soil_conditions": soil_cond if ftype == "soil" else None,
                    "season": season,
                    "sowing_window": sowing_win if ftype == "season_sowing" else None,
                    "duration_days": duration if ftype == "duration" else None,
                    "seed_rate": seed_rate if ftype == "seed_rate" else None,
                    "spacing": spacing if ftype == "spacing" else None,
                    "nutrient_guidance": nutrient if ftype == "nutrient_guidance" else None,
                    "irrigation_guidance": irrigation if ftype == "water_irrigation" else None,
                    "crop_protection": protection if ftype == "crop_protection" else None,
                    "source_applicability": geo_orig,
                    "extracted_value_raw": val_raw,
                    "extracted_value_normalized": val_raw,
                    "extracted_unit": unit,
                    "missing_unit_flag": missing_unit,
                    "evidence_tier": (
                        "tier_2"
                        if is_icrisat
                        else ("tier_1" if "icar" in (default_source_region or "").lower() or ftype != "general_advice" else "tier_2")
                    ),
                    "temporal_status": temp_status,
                    "applicable_year": publication_year,
                    "evidence_category": ev_category,
                    "source_region_zone": pdkv_zone or _detect_pdkv_source_zone(geo_orig or ""),
                    "taluka_exceptions": taluka_exc,
                    "language_code": lang_code,
                    "contains_third_party_material": third_party_flag,
                    "third_party_rights_note": third_party_note,
                    "ai_generated_fraction_note": icrisat_ai_note,
                    "page_or_table_ref": page_ref,
                    "supporting_passage": block[:450],
                    "extraction_method": extraction_method,
                }
            )
    return candidates


def extract_pdf_with_ocr_fallback(
    db: Any,
    *,
    raw_bytes: bytes,
    filename: str,
    publication_year: Optional[int],
    default_source_region: Optional[str],
    is_icar_2025: bool = False,
    source_key: Optional[str] = None,
    language_hint: Optional[str] = None,
    ocr_client: Optional[OllamaOCRClient] = None,
) -> ExtractedDocumentResult:
    """Extract PDF page-by-page with native text first and local OCR fallback for scanned pages."""
    try:
        reader = pypdf.PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise AdapterValidationError(f"Malformed or unreadable PDF '{filename}': {exc}") from exc

    if reader.is_encrypted:
        raise AdapterValidationError(f"PDF '{filename}' is encrypted and cannot be extracted automatically.")

    pages: List[Dict[str, Any]] = []
    candidates: List[Dict[str, Any]] = []
    ocr_pages_count = 0
    ocr_unavailable_pages: List[int] = []
    warnings: List[str] = []
    client = ocr_client or OllamaOCRClient()

    for idx, page in enumerate(reader.pages, start=1):
        native_text = (page.extract_text() or "").strip()
        if len(native_text) >= 25:
            pages.append(
                {
                    "page_number": idx,
                    "text": native_text,
                    "extraction_mode": "native_text",
                    "ocr_status": "not_needed",
                }
            )
            candidates.extend(
                _split_candidates_from_page(
                    db,
                    page_number=idx,
                    text=native_text,
                    extraction_method="deterministic_pdf_parser",
                    publication_year=publication_year,
                    default_source_region=default_source_region,
                    is_icar_2025=is_icar_2025,
                    source_key=source_key,
                    language_hint=language_hint,
                )
            )
            continue

        # Native text sparse/empty -> attempt local OCR on embedded page raster images (never fabricate!)
        page_imgs: List[bytes] = []
        for img_obj in getattr(page, "images", []):
            try:
                pil_img = Image.open(io.BytesIO(img_obj.data)).convert("RGB")
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                page_imgs.append(buf.getvalue())
            except Exception as exc:
                logger.warning("Failed decoding PDF image on page %s: %s", idx, exc)

        if not page_imgs:
            pages.append(
                {
                    "page_number": idx,
                    "text": native_text,
                    "extraction_mode": "native_empty",
                    "ocr_status": "no_embedded_images",
                }
            )
            if not native_text:
                warnings.append(f"Page {idx} had no extractable text or embedded images.")
            continue

        ocr_chunks: List[str] = []
        provider_offline = False
        for img_bytes in page_imgs:
            res = client.transcribe_image(img_bytes, mime_type="image/png")
            if isinstance(res, OCRProviderUnavailableResponse):
                provider_offline = True
                warnings.append(f"Page {idx} requires OCR, but local OCR provider is unavailable: {res.reason}")
                break
            if isinstance(res, str) and res.strip():
                ocr_chunks.append(res.strip())

        if provider_offline:
            ocr_unavailable_pages.append(idx)
            pages.append(
                {
                    "page_number": idx,
                    "text": native_text,
                    "extraction_mode": "ocr_provider_unavailable",
                    "ocr_status": "ocr_provider_unavailable",
                }
            )
            continue

        combined_ocr = "\n\n".join(ocr_chunks).strip()
        if combined_ocr:
            ocr_pages_count += 1
            pages.append(
                {
                    "page_number": idx,
                    "text": combined_ocr,
                    "extraction_mode": "local_ocr_glm",
                    "ocr_status": "ocr_extracted_pending_review",
                }
            )
            candidates.extend(
                _split_candidates_from_page(
                    db,
                    page_number=idx,
                    text=combined_ocr,
                    extraction_method="local_ocr_glm",
                    publication_year=publication_year,
                    default_source_region=default_source_region,
                    is_icar_2025=is_icar_2025,
                    source_key=source_key,
                    language_hint=language_hint,
                )
            )

    if not pages:
        raise AdapterValidationError(f"PDF '{filename}' contains zero pages.")

    return ExtractedDocumentResult(
        page_count=len(pages),
        pages=pages,
        ocr_pages_count=ocr_pages_count,
        ocr_unavailable_pages=ocr_unavailable_pages,
        candidates=candidates,
        warnings=warnings,
    )


def extract_html_document(
    db: Any,
    *,
    raw_bytes: bytes,
    source_url: str,
    publication_year: Optional[int],
    default_source_region: Optional[str],
    source_key: Optional[str] = None,
    language_hint: Optional[str] = None,
) -> ExtractedDocumentResult:
    """Extract visible structured text sections from an allowlisted official HTML page."""
    try:
        html_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        html_text = raw_bytes.decode("latin-1", errors="replace")

    parser = _StructuredHtmlExtractor()
    parser.feed(html_text)
    blocks = parser.get_blocks()
    full_text = "\n\n".join(b["text"] for b in blocks if len(b["text"]) >= 5)
    if not full_text.strip():
        raise AdapterValidationError(f"HTML page at '{source_url}' contained no readable text blocks.")

    pages = [
        {
            "page_number": 1,
            "text": full_text[:100000],
            "extraction_mode": "html_structured",
            "ocr_status": "not_needed",
            "source_url": source_url,
        }
    ]
    candidates = _split_candidates_from_page(
        db,
        page_number=1,
        text=full_text,
        extraction_method="deterministic_html_extractor",
        publication_year=publication_year,
        default_source_region=default_source_region,
        is_icar_2025=False,
        source_key=source_key,
        language_hint=language_hint,
    )
    return ExtractedDocumentResult(
        page_count=1,
        pages=pages,
        ocr_pages_count=0,
        ocr_unavailable_pages=[],
        candidates=candidates,
        warnings=[],
    )
