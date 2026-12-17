"""Reusable file validation, private storage, and tabular/JSON/XLSX/PDF/spatial adapters."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
import pypdf

MAX_DATASET_UPLOAD_BYTES: int = 50 * 1024 * 1024  # 50 MB
LOCAL_DATASET_STORAGE_DIR = Path("data_cache/agri_datasets")

TABULAR_FORMATS = ("csv", "xlsx", "json")
SPATIAL_FORMATS = ("geojson", "gpkg", "shapefile")
DOCUMENT_FORMATS = ("pdf",)
ALL_SUPPORTED_FORMATS = TABULAR_FORMATS + SPATIAL_FORMATS + DOCUMENT_FORMATS


class AdapterValidationError(ValueError):
    """Raised when uploaded dataset fails format, encoding, size, schema, or security validation."""


@dataclass(frozen=True)
class ExtractedPdfDocument:
    page_count: int
    pages: List[Dict[str, Any]]  # [{"page_number": 1, "text": "..."}]
    metadata: Dict[str, Any]


def sanitize_dataset_filename(filename: str) -> str:
    base = os.path.basename(filename or "dataset")
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "_", base)
    if cleaned.startswith("."):
        cleaned = "dataset" + cleaned
    return cleaned or "dataset.bin"


def detect_supported_format(filename: str) -> str:
    lower = (filename or "").lower().strip()
    if lower.endswith(".csv"):
        return "csv"
    if lower.endswith(".xlsx"):
        return "xlsx"
    if lower.endswith(".geojson"):
        return "geojson"
    if lower.endswith(".json"):
        return "json"
    if lower.endswith(".gpkg"):
        return "gpkg"
    if lower.endswith(".zip") or lower.endswith(".shp"):
        return "shapefile"
    if lower.endswith(".pdf"):
        return "pdf"
    raise AdapterValidationError(
        f"Unsupported dataset format for '{filename}'. Allowed: CSV, XLSX, JSON, GeoJSON, GeoPackage (.gpkg), Shapefile (.zip/.shp), PDF."
    )


def validate_upload_bytes(raw_bytes: bytes, filename: str, max_bytes: int = MAX_DATASET_UPLOAD_BYTES) -> Tuple[str, str, int]:
    if not raw_bytes:
        raise AdapterValidationError(f"Uploaded file '{filename}' is empty.")
    size = len(raw_bytes)
    if size > max_bytes:
        raise AdapterValidationError(
            f"Uploaded file '{filename}' ({size} bytes) exceeds maximum allowed limit ({max_bytes} bytes)."
        )
    fmt = detect_supported_format(filename)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    return fmt, sha256, size


def store_private_dataset_artifact(
    *,
    source_key: str,
    version_label: str,
    filename: str,
    raw_bytes: bytes,
    base_dir: Path = LOCAL_DATASET_STORAGE_DIR,
) -> str:
    safe_source = re.sub(r"[^a-zA-Z0-9._-]", "_", source_key)
    safe_ver = re.sub(r"[^a-zA-Z0-9._-]", "_", version_label)
    safe_name = sanitize_dataset_filename(filename)
    target_dir = base_dir / safe_source / safe_ver
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / safe_name
    target_path.write_bytes(raw_bytes)
    return str(target_path)


def parse_csv_bytes(raw_bytes: bytes) -> Tuple[List[str], List[Dict[str, Any]]]:
    text: Optional[str] = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise AdapterValidationError("CSV file encoding could not be decoded cleanly.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise AdapterValidationError("CSV file is missing a header row.")
    headers = [str(h).strip() for h in reader.fieldnames]
    rows: List[Dict[str, Any]] = []
    for row in reader:
        cleaned = {str(k).strip(): v for k, v in row.items() if k is not None}
        if any(val not in (None, "") for val in cleaned.values()):
            rows.append(cleaned)
    if not rows:
        raise AdapterValidationError("CSV dataset contains zero data rows.")
    return headers, rows


def parse_xlsx_bytes(raw_bytes: bytes, sheet_name: Optional[str] = None) -> Tuple[List[str], List[Dict[str, Any]]]:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    except Exception as exc:
        raise AdapterValidationError(f"Malformed XLSX workbook: {exc}") from exc

    if not wb.sheetnames:
        raise AdapterValidationError("XLSX workbook contains no worksheets.")
    ws = wb[sheet_name] if (sheet_name and sheet_name in wb.sheetnames) else wb[wb.sheetnames[0]]
    all_rows = list(ws.iter_rows(values_only=True))
    if len(all_rows) < 2:
        raise AdapterValidationError("XLSX worksheet must contain a header row and at least one data row.")

    headers = [str(h).strip() if h is not None else f"col_{idx}" for idx, h in enumerate(all_rows[0])]
    rows: List[Dict[str, Any]] = []
    for raw_row in all_rows[1:]:
        record = {headers[i]: (raw_row[i] if i < len(raw_row) else None) for i in range(len(headers))}
        if any(v not in (None, "") for v in record.values()):
            rows.append(record)
    if not rows:
        raise AdapterValidationError("XLSX worksheet contains zero non-empty data rows.")
    return headers, rows


def parse_json_records_bytes(raw_bytes: bytes) -> Tuple[List[str], List[Dict[str, Any]]]:
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise AdapterValidationError(f"Invalid JSON encoding or syntax: {exc}") from exc

    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict) and isinstance(payload.get("records"), list):
        records = payload["records"]
    elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
        records = payload["data"]
    else:
        raise AdapterValidationError("JSON tabular dataset must be a list of objects or contain 'records'/'data' list.")

    if not records or not all(isinstance(r, dict) for r in records):
        raise AdapterValidationError("JSON dataset must contain at least one record object.")
    headers = list(dict.fromkeys(k for rec in records for k in rec.keys()))
    return headers, records


def extract_pdf_document_pages(raw_bytes: bytes, filename: str) -> ExtractedPdfDocument:
    try:
        reader = pypdf.PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise AdapterValidationError(f"Malformed or unreadable PDF '{filename}': {exc}") from exc

    if reader.is_encrypted:
        raise AdapterValidationError(f"PDF '{filename}' is encrypted and cannot be parsed automatically.")

    pages: List[Dict[str, Any]] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        pages.append({"page_number": idx, "text": txt})

    if not pages or all(not p["text"] for p in pages):
        raise AdapterValidationError(
            f"PDF '{filename}' contains no extractable text layer (scanned/image-only PDF requires explicit OCR workflow)."
        )

    meta_raw = reader.metadata or {}
    meta = {str(k).lstrip("/"): str(v) for k, v in meta_raw.items() if v is not None}
    return ExtractedPdfDocument(page_count=len(pages), pages=pages, metadata=meta)
