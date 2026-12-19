"""Phase 5B Vidarbha Batch 1 discovery and resumable idempotent ingestion orchestration."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urljoin

import httpx
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.data_foundation import DataSourceRegistryModel
from cropnet.services.api.app.services.data_foundation.adapters import AdapterValidationError
from cropnet.services.api.app.services.evidence_activation.governance import compute_activation_readiness
from cropnet.services.api.app.services.evidence_activation.sources_catalog import (
    VIDARBHA_DISTRICTS,
    seed_official_evidence_sources,
)
from cropnet.services.api.app.services.evidence_activation.url_ingestor import (
    AllowlistSecurityError,
    ControlledUrlIngestionError,
    ingest_official_source_url,
    validate_allowlisted_url,
)
from cropnet.services.api.app.services.soil_ocr.ollama_client import OllamaOCRClient

VIDARBHA_BATCH1_SOURCE_KEYS: tuple[str, ...] = (
    "pdkv_research_recommendations_index",
    "pdkv_cotton_research_recommendations",
    "pdkv_pigeonpea_research_recommendations",
    "pdkv_yavatmal_research_activities",
    "pdkv_amravati_regional_research_centre",
    "pdkv_aicrp_soybean_amravati",
    "pdkv_joint_agresco_2024_en",
    "pdkv_joint_agresco_2024_mr",
    "pdkv_joint_agresco_2025_en",
    "pdkv_joint_agresco_2025_mr",
    "pdkv_joint_agresco_2026_mr",
    "icar_crida_maharashtra_contingency_catalogue",
    "icar_crida_nagpur_contingency_plan",
    "icar_crida_amravati_contingency_plan",
)

PHASE5C_CURRENT_SOURCE_KEYS: tuple[str, ...] = (
    "icar_crida_ccp_portal",
    "icrisat_maharashtra_anticipatory_plan_2026",
)

_YEAR_RE = re.compile(r"\b(20[12][0-9])\b")


class _AnchorCollector(HTMLParser):
    """Collect `<a href=...>` links and their visible anchor text from HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.links: List[Dict[str, str]] = []
        self._current_href: Optional[str] = None
        self._current_text: List[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() == "a":
            href = dict(attrs).get("href")
            if href:
                self._current_href = href.strip()
                self._current_text = []

    def handle_data(self, data: str) -> None:
        if self._current_href is not None:
            self._current_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._current_href is not None:
            label = re.sub(r"\s+", " ", "".join(self._current_text)).strip()
            self.links.append({"href": self._current_href, "label": label})
            self._current_href = None
            self._current_text = []


def discover_pdkv_agresco_links(
    html: str,
    *,
    base_url: str = "https://www.pdkv.ac.in/?page_id=124",
) -> Dict[str, Any]:
    """Extract only actually linked Joint AGRESCO PDFs from PDKV index HTML without inventing missing English URLs."""
    parser = _AnchorCollector()
    parser.feed(html or "")

    discovered_pdfs: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    years_found: set[int] = set()
    has_2026_mr = False
    has_2026_en = False

    for link in parser.links:
        abs_url = urljoin(base_url, link["href"])
        if not abs_url.lower().endswith(".pdf"):
            continue
        try:
            validate_allowlisted_url(abs_url)
        except AllowlistSecurityError:
            continue
        if abs_url in seen_urls:
            continue
        seen_urls.add(abs_url)

        combined = f"{abs_url} {link['label']}".lower()
        year_match = _YEAR_RE.search(abs_url) or _YEAR_RE.search(link["label"])
        pub_year = int(year_match.group(1)) if year_match else None
        if pub_year is not None:
            years_found.add(pub_year)

        if "marathi" in combined or "मराठी" in combined or "mr." in combined:
            lang = "mr"
        else:
            lang = "en"

        if pub_year == 2026:
            if lang == "mr":
                has_2026_mr = True
            else:
                has_2026_en = True

        discovered_pdfs.append(
            {
                "url": abs_url,
                "label": link["label"],
                "language_code": lang,
                "publication_year": pub_year,
            }
        )

    return {
        "base_url": base_url,
        "discovered_pdf_count": len(discovered_pdfs),
        "years_detected": sorted(years_found, reverse=True),
        "english_pdfs": [d for d in discovered_pdfs if d["language_code"] == "en"],
        "marathi_pdfs": [d for d in discovered_pdfs if d["language_code"] == "mr"],
        "joint_agresco_2026_marathi_linked": has_2026_mr,
        "joint_agresco_2026_english_linked": has_2026_en,
        "discovered_pdfs": discovered_pdfs,
    }


def discover_icar_crida_maharashtra_links(
    html: str,
    *,
    base_url: str = "https://www.icar-crida.res.in/Crop_Contingency_Plan.html",
) -> Dict[str, Any]:
    """Extract verified Maharashtra / Vidarbha district contingency PDFs from official ICAR-CRIDA catalogue HTML."""
    parser = _AnchorCollector()
    parser.feed(html or "")

    maharashtra_plans: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    vidarbha_lookup = {d.lower(): d for d in VIDARBHA_DISTRICTS}

    for link in parser.links:
        abs_url = urljoin(base_url, link["href"])
        if not abs_url.lower().endswith(".pdf"):
            continue
        lower_combined = f"{abs_url} {link['label']}".lower()
        if "maharastra" not in lower_combined and "maharashtra" not in lower_combined and "pdkv" not in lower_combined:
            # Also capture if link label matches a Vidarbha district directly under CRIDA PDF links
            if not any(d in lower_combined for d in vidarbha_lookup):
                continue
        try:
            validate_allowlisted_url(abs_url)
        except AllowlistSecurityError:
            continue
        if abs_url in seen_urls:
            continue
        seen_urls.add(abs_url)

        filename = abs_url.rstrip("/").split("/")[-1]
        label_and_file = f"{link['label']} {filename}".lower()
        district_guess = link["label"].strip() or re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE)
        matched_vidarbha = next(
            (
                v
                for k, v in vidarbha_lookup.items()
                if k in label_and_file or (k == "buldana" and "buldhana" in label_and_file)
            ),
            None,
        )
        if matched_vidarbha is None:
            matched_vidarbha = next(
                (
                    v
                    for k, v in vidarbha_lookup.items()
                    if k in lower_combined or (k == "buldana" and "buldhana" in lower_combined)
                ),
                None,
            )
        maharashtra_plans.append(
            {
                "url": abs_url,
                "label": link["label"],
                "district": matched_vidarbha or district_guess,
                "is_vidarbha_district": matched_vidarbha is not None,
                "evidence_category": "contingency_plan",
            }
        )

    return {
        "base_url": base_url,
        "discovered_plan_count": len(maharashtra_plans),
        "vidarbha_plans_count": sum(1 for p in maharashtra_plans if p["is_vidarbha_district"]),
        "plans": maharashtra_plans,
    }


def discover_icar_crida_ccp_portal(
    html: str,
    *,
    base_url: str = "https://icar-crida.res.in/ccp.html",
) -> Dict[str, Any]:
    """Inspect non-www ICAR-CRIDA ccp.html portal for documented Maharashtra / Vidarbha contingency endpoints and links."""
    parser = _AnchorCollector()
    parser.feed(html or "")

    vidarbha_lookup = {d.lower(): d for d in VIDARBHA_DISTRICTS}
    maharashtra_links: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for link in parser.links:
        abs_url = urljoin(base_url, link["href"])
        combined = f"{abs_url} {link['label']}".lower()
        if not (".pdf" in abs_url.lower() or "maharas" in combined or "vidarbha" in combined or any(d in combined for d in vidarbha_lookup)):
            continue
        try:
            validate_allowlisted_url(abs_url)
        except AllowlistSecurityError:
            continue
        if abs_url in seen:
            continue
        seen.add(abs_url)
        fname = abs_url.rstrip("/").split("/")[-1]
        lf = f"{link['label']} {fname}".lower()
        matched_v = next((v for k, v in vidarbha_lookup.items() if k in lf or (k == "buldana" and "buldhana" in lf)), None)
        maharashtra_links.append(
            {
                "url": abs_url,
                "label": link["label"],
                "district": matched_v or (link["label"].strip() or fname),
                "is_vidarbha_district": matched_v is not None,
                "evidence_category": "contingency_plan",
            }
        )

    # Also detect documented API / JSON endpoints declared cleanly in portal HTML (never invented)
    api_endpoints: List[str] = []
    for m in re.finditer(r"""["'](https?://[^"'\s<>]+|/[^"'\s<>]*(?:\.json|\.php|\.aspx|api/)[^"'\s<>]*)["']""", html or "", re.IGNORECASE):
        candidate_ep = urljoin(base_url, m.group(1))
        try:
            validate_allowlisted_url(candidate_ep)
            if candidate_ep not in api_endpoints:
                api_endpoints.append(candidate_ep)
        except AllowlistSecurityError:
            continue

    copyright_notice = None
    m_copy = re.search(r"(Copyright[^<\n]{5,180}|©[^<\n]{5,180})", html or "", re.IGNORECASE)
    if m_copy:
        copyright_notice = re.sub(r"\s+", " ", m_copy.group(1)).strip()

    return {
        "portal_url": base_url,
        "copyright_notice": copyright_notice,
        "discovered_links_count": len(maharashtra_links),
        "vidarbha_links_count": sum(1 for item in maharashtra_links if item["is_vidarbha_district"]),
        "maharashtra_links": maharashtra_links,
        "documented_endpoints": api_endpoints,
    }


def run_vidarbha_evidence_batch(
    db: Session,
    *,
    source_keys: Optional[Sequence[str]] = None,
    triggered_by: Optional[str] = None,
    transport: Optional[httpx.BaseTransport] = None,
    ocr_client: Optional[OllamaOCRClient] = None,
    resume_failed_only: bool = False,
) -> Dict[str, Any]:
    """Execute idempotent, resumable Vidarbha Batch 1 ingestion without crashing on unreachable/TLS-blocked hosts."""
    seed_official_evidence_sources(db)
    target_keys = list(source_keys) if source_keys else list(VIDARBHA_BATCH1_SOURCE_KEYS)

    results: List[Dict[str, Any]] = []
    succeeded = 0
    deduplicated = 0
    skipped_resumed = 0
    failed = 0
    total_candidates = 0

    for s_key in target_keys:
        src = db.query(DataSourceRegistryModel).filter(DataSourceRegistryModel.source_key == s_key).first()
        if src is None:
            failed += 1
            results.append(
                {
                    "source_key": s_key,
                    "status": "failed",
                    "error": f"Unknown source_key '{s_key}'.",
                    "candidates_extracted": 0,
                }
            )
            continue

        if (
            resume_failed_only
            and src.ingestion_status == "ingested_pending_review"
            and not getattr(src, "last_ingestion_error", None)
        ):
            skipped_resumed += 1
            results.append(
                {
                    "source_key": s_key,
                    "status": "skipped_already_ingested",
                    "language_code": getattr(src, "language_code", "en") or "en",
                    "licence_status": src.licence_status,
                    "candidates_extracted": 0,
                }
            )
            continue

        try:
            res = ingest_official_source_url(
                db,
                source_key=s_key,
                triggered_by=triggered_by,
                transport=transport,
                ocr_client=ocr_client,
            )
            st = res.get("status")
            c_cnt = int(res.get("candidates_extracted") or 0)
            total_candidates += c_cnt
            if st in ("already_ingested", "duplicate_skipped"):
                deduplicated += 1
            else:
                succeeded += 1
            results.append(
                {
                    "source_key": s_key,
                    "status": st,
                    "language_code": getattr(src, "language_code", "en") or "en",
                    "licence_status": src.licence_status,
                    "document_id": res.get("document_id"),
                    "page_count": res.get("page_count"),
                    "ocr_pages_count": res.get("ocr_pages_count", 0),
                    "candidates_extracted": c_cnt,
                    "warnings": res.get("warnings", []),
                    "error": None,
                }
            )
        except (AllowlistSecurityError, ControlledUrlIngestionError, AdapterValidationError) as exc:
            failed += 1
            db.refresh(src)
            results.append(
                {
                    "source_key": s_key,
                    "status": src.ingestion_status or "failed",
                    "language_code": getattr(src, "language_code", "en") or "en",
                    "licence_status": src.licence_status,
                    "access_status": src.access_status,
                    "candidates_extracted": 0,
                    "error": str(exc),
                }
            )
        except Exception as exc:  # pragma: no cover - defensive batch isolation
            failed += 1
            src.ingestion_status = "batch_error"
            src.last_ingestion_error = str(exc)
            db.commit()
            results.append(
                {
                    "source_key": s_key,
                    "status": "batch_error",
                    "language_code": getattr(src, "language_code", "en") or "en",
                    "licence_status": src.licence_status,
                    "candidates_extracted": 0,
                    "error": str(exc),
                }
            )

    readiness = compute_activation_readiness(db)
    return {
        "batch_name": "vidarbha_evidence_batch_1",
        "total_sources_targeted": len(target_keys),
        "succeeded_count": succeeded,
        "deduplicated_count": deduplicated,
        "skipped_already_ingested_count": skipped_resumed,
        "failed_count": failed,
        "total_candidates_extracted": total_candidates,
        "results": results,
        "readiness_summary": {
            "crops_passing_phase4_gate": readiness["crops_passing_phase4_gate"],
            "vidarbha_batch1_cohort": readiness["vidarbha_batch1_cohort"],
            "contingency_candidates_count": readiness["contingency_candidates_count"],
        },
    }
