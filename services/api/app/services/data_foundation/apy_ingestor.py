"""Idempotent DES / canonical APY statistics ingestion preserving raw fields, missing values, units, and anomalies."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.data_foundation import (
    ApyObservationModel,
    DataIngestionRunModel,
    DatasetVersionModel,
    DataSourceRegistryModel,
    DataValidationIssueModel,
)
from cropnet.services.api.app.services.data_foundation.adapters import (
    AdapterValidationError,
    parse_csv_bytes,
    parse_json_records_bytes,
    parse_xlsx_bytes,
    store_private_dataset_artifact,
    validate_upload_bytes,
)
from cropnet.services.api.app.services.data_foundation.crop_aliases import (
    ensure_canonical_crops_seeded,
    resolve_crop_alias,
)

PARSER_VERSION_APY = "apy_ingestor_v1.0"
DEFAULT_APY_CSV_PATH = (
    Path(__file__).resolve().parents[2] / "rashkar" / "data" / "maharashtra_apy_canonical.csv"
)

SEASON_NORMALIZATION_MAP: Dict[str, str] = {
    "kharif": "kharif",
    "rabi": "rabi",
    "summer": "summer",
    "zaid": "summer",
    "autumn": "autumn",
    "winter": "rabi",
    "whole year": "whole_year",
    "whole_year": "whole_year",
    "annual": "whole_year",
    "perennial": "whole_year",
}


class ApyIngestionError(ValueError):
    """Raised when APY dataset violates required schema, provenance, or publication immutability."""


@dataclass(frozen=True)
class ApyIngestionSummary:
    source_id: str
    dataset_version_id: str
    ingestion_run_id: str
    status: str  # "completed" | "completed_with_warnings" | "already_ingested"
    records_total: int
    records_ingested: int
    duplicate_count: int
    anomaly_count: int
    is_stale: bool
    freshness_note: Optional[str]


def _to_float_or_none(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, bool):
        return None
    s = str(val).strip()
    if s == "" or s.lower() in {"na", "n/a", "nan", "null", "none", "-", ".."}:
        return None
    try:
        f = float(s.replace(",", ""))
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _parse_year(val: Any) -> Optional[int]:
    if val is None:
        return None
    s = str(val).strip()
    # Handle formats like "1997", "1997-98", "2022-2023"
    head = s.split("-")[0].strip()
    try:
        yr = int(float(head))
        return yr if 1900 <= yr <= 2100 else None
    except ValueError:
        return None


def _normalize_area_to_hectares(val: Optional[float], unit: str) -> Optional[float]:
    if val is None:
        return None
    u = unit.strip().lower()
    if u in {"ha", "hectare", "hectares"}:
        return val
    if u in {"000 ha", "000 hectares", "thousand hectares"}:
        return val * 1000.0
    if u in {"acre", "acres", "ac"}:
        return val / 2.471053814671653
    raise ApyIngestionError(f"Unsupported area unit '{unit}'.")


def _normalize_production_to_tonnes(val: Optional[float], unit: str) -> Optional[float]:
    if val is None:
        return None
    u = unit.strip().lower()
    if u in {"t", "tonne", "tonnes", "metric tonne", "metric tonnes"}:
        return val
    if u in {"000 t", "000 tonnes", "thousand tonnes"}:
        return val * 1000.0
    if u in {"kg", "kilogram", "kilograms"}:
        return val / 1000.0
    if u in {"quintal", "quintals", "qtl"}:
        return val / 10.0
    raise ApyIngestionError(f"Unsupported production unit '{unit}'.")


def _normalize_yield_to_t_ha(val: Optional[float], unit: str) -> Optional[float]:
    if val is None:
        return None
    u = unit.strip().lower()
    if u in {"t/ha", "tonne/hectare", "tonnes/hectare", "tonne/ha"}:
        return val
    if u in {"kg/ha", "kg/hectare"}:
        return val / 1000.0
    if u in {"qtl/ha", "quintal/hectare"}:
        return val / 10.0
    raise ApyIngestionError(f"Unsupported yield unit '{unit}'.")


def _pick(row: Dict[str, Any], candidates: Tuple[str, ...]) -> Any:
    lower_map = {k.strip().lower(): v for k, v in row.items()}
    for c in candidates:
        if c.lower() in lower_map:
            return lower_map[c.lower()]
    return None


def ensure_default_apy_source(db: Session) -> DataSourceRegistryModel:
    src = (
        db.query(DataSourceRegistryModel)
        .filter(DataSourceRegistryModel.source_key == "des_apy_maharashtra")
        .first()
    )
    if src is not None:
        return src
    src = DataSourceRegistryModel(
        source_key="des_apy_maharashtra",
        source_name="Directorate of Economics and Statistics (DES) / Maharashtra APY Crop Statistics",
        publisher="Ministry of Agriculture & Farmers Welfare (DES), Government of India",
        source_category="apy_statistics",
        institution_type="government",
        source_url="https://aps.dac.gov.in/APY/Public_Report1.aspx",
        geographic_coverage="Maharashtra (36 districts)",
        temporal_resolution="Annual / Seasonal (1997-2019 historical canonical baseline)",
        spatial_resolution="District",
        units_metadata={"area": "hectare", "production": "tonne", "yield": "tonne/hectare"},
        licence_name="Government Open Data License - India (GODL)",
        licence_url="https://data.gov.in/government-open-data-license-india",
        attribution_requirement="Source: Directorate of Economics & Statistics, Ministry of Agriculture & Farmers Welfare, Govt. of India",
        redistribution_allowed=True,
        licence_status="verified_reusable",
        access_status="available",
    )
    db.add(src)
    db.commit()
    db.refresh(src)
    return src


def ingest_apy_dataset(
    db: Session,
    *,
    raw_bytes: bytes,
    filename: str,
    version_label: str,
    dataset_title: str,
    source_key: str = "des_apy_maharashtra",
    triggered_by: Optional[str] = None,
    source_period: Optional[str] = None,
    source_last_updated: Optional[date] = None,
    reference_period_start: Optional[str] = None,
    reference_period_end: Optional[str] = None,
    area_unit: str = "hectare",
    production_unit: str = "tonne",
    yield_unit: str = "tonne/hectare",
    publish_after_ingest: bool = True,
) -> ApyIngestionSummary:
    """Ingest CSV/XLSX/JSON APY dataset idempotently with unit normalization, null retention, and anomaly checks."""
    fmt, sha256, size_bytes = validate_upload_bytes(raw_bytes, filename)
    if fmt not in ("csv", "xlsx", "json"):
        raise ApyIngestionError(f"APY ingestion expects CSV, XLSX, or JSON; received '{fmt}'.")

    src = (
        db.query(DataSourceRegistryModel)
        .filter(DataSourceRegistryModel.source_key == source_key)
        .first()
    )
    if src is None:
        if source_key == "des_apy_maharashtra":
            src = ensure_default_apy_source(db)
        else:
            raise ApyIngestionError(f"Registered data source '{source_key}' not found.")

    if src.licence_status != "verified_reusable":
        raise ApyIngestionError(
            f"Source '{source_key}' has licence_status='{src.licence_status}'; only 'verified_reusable' datasets may be operationalized."
        )

    existing_sha = (
        db.query(DatasetVersionModel)
        .filter(
            DatasetVersionModel.source_id == src.id,
            DatasetVersionModel.content_sha256 == sha256,
        )
        .first()
    )
    if existing_sha is not None:
        last_run = (
            db.query(DataIngestionRunModel)
            .filter(DataIngestionRunModel.dataset_version_id == existing_sha.id)
            .order_by(DataIngestionRunModel.started_at.desc())
            .first()
        )
        return ApyIngestionSummary(
            source_id=src.id,
            dataset_version_id=existing_sha.id,
            ingestion_run_id=last_run.id if last_run else "",
            status="already_ingested",
            records_total=last_run.records_total if last_run else 0,
            records_ingested=last_run.records_ingested if last_run else 0,
            duplicate_count=last_run.duplicate_count if last_run else 0,
            anomaly_count=last_run.anomaly_count if last_run else 0,
            is_stale=existing_sha.is_stale,
            freshness_note=existing_sha.freshness_note,
        )

    existing_ver = (
        db.query(DatasetVersionModel)
        .filter(
            DatasetVersionModel.source_id == src.id,
            DatasetVersionModel.version_label == version_label,
        )
        .first()
    )
    if existing_ver is not None:
        raise ApyIngestionError(
            f"Version '{version_label}' already exists for source '{source_key}' (status={existing_ver.status}). "
            "Historical dataset versions are immutable; supply a new version_label."
        )

    if fmt == "csv":
        _, rows = parse_csv_bytes(raw_bytes)
    elif fmt == "xlsx":
        _, rows = parse_xlsx_bytes(raw_bytes)
    else:
        _, rows = parse_json_records_bytes(raw_bytes)

    ensure_canonical_crops_seeded(db)

    storage_uri = store_private_dataset_artifact(
        source_key=source_key,
        version_label=version_label,
        filename=filename,
        raw_bytes=raw_bytes,
    )

    years_seen = [
        y
        for y in (_parse_year(_pick(r, ("crop_year", "year", "Crop_Year"))) for r in rows)
        if y is not None
    ]
    min_year = str(min(years_seen)) if years_seen else reference_period_start
    max_year = str(max(years_seen)) if years_seen else reference_period_end
    effective_period = source_period or (f"{min_year}-{max_year}" if min_year and max_year else None)

    current_year = datetime.utcnow().year
    is_stale = bool(max_year and int(max_year) <= current_year - 3)
    freshness_note = (
        f"Historical APY coverage ends at {max_year}; treat as historical reference statistics, not current-season yield."
        if is_stale
        else None
    )

    version_row = DatasetVersionModel(
        source_id=src.id,
        version_label=version_label,
        dataset_title=dataset_title,
        source_url=src.source_url,
        access_date=date.today(),
        publication_date=source_last_updated,
        reference_period_start=reference_period_start or min_year,
        reference_period_end=reference_period_end or max_year,
        geographic_coverage=src.geographic_coverage,
        temporal_resolution=src.temporal_resolution,
        spatial_resolution=src.spatial_resolution,
        units_json={"area": area_unit, "production": production_unit, "yield": yield_unit},
        licence_name=src.licence_name,
        attribution_requirement=src.attribution_requirement,
        redistribution_allowed=src.redistribution_allowed,
        content_sha256=sha256,
        parser_version=PARSER_VERSION_APY,
        file_format=fmt,
        file_size_bytes=size_bytes,
        storage_uri=storage_uri,
        status="ingesting",
        is_stale=is_stale,
        freshness_note=freshness_note,
        created_by=triggered_by,
    )
    db.add(version_row)
    db.flush()

    run_row = DataIngestionRunModel(
        dataset_version_id=version_row.id,
        triggered_by=triggered_by,
        adapter_name="apy_ingestor",
        parser_version=PARSER_VERSION_APY,
        status="started",
        records_total=len(rows),
    )
    db.add(run_row)
    db.flush()

    seen_keys = set()
    ingested_count = 0
    skipped_count = 0
    duplicate_count = 0
    anomaly_count = 0

    apy_objects: List[ApyObservationModel] = []
    issue_objects: List[DataValidationIssueModel] = []
    alias_cache: Dict[str, Dict[str, Any]] = {}

    for row_idx, raw in enumerate(rows, start=1):
        state_val = str(_pick(raw, ("state", "state_name", "State_Name")) or "Maharashtra").strip()
        district_val = _pick(raw, ("district", "district_name", "District_Name"))
        crop_raw = _pick(raw, ("crop_name_raw", "crop", "Crop"))
        year_val = _parse_year(_pick(raw, ("crop_year", "year", "Crop_Year")))
        season_raw = _pick(raw, ("season_raw", "season", "Season"))

        if not district_val or not crop_raw or year_val is None or not season_raw:
            skipped_count += 1
            anomaly_count += 1
            issue_objects.append(
                DataValidationIssueModel(
                    ingestion_run_id=run_row.id,
                    dataset_version_id=version_row.id,
                    severity="error",
                    issue_code="missing_required_apy_dimension",
                    row_number=row_idx,
                    message=f"Row {row_idx} missing required district/crop/year/season metadata; row skipped.",
                    context_json={"raw": raw},
                )
            )
            continue

        district_str = str(district_val).strip()
        crop_raw_str = str(crop_raw).strip()
        season_raw_str = str(season_raw)
        season_norm = SEASON_NORMALIZATION_MAP.get(season_raw_str.strip().lower(), season_raw_str.strip().lower())

        raw_area = _to_float_or_none(_pick(raw, ("area_ha", "area", "Area")))
        raw_prod = _to_float_or_none(_pick(raw, ("production_tonnes", "production", "Production")))
        raw_yield = _to_float_or_none(_pick(raw, ("yield_t_ha", "yield", "Yield")))

        area_ha = _normalize_area_to_hectares(raw_area, area_unit)
        prod_t = _normalize_production_to_tonnes(raw_prod, production_unit)
        yield_t_ha = _normalize_yield_to_t_ha(raw_yield, yield_unit)
        calc_yield = round(prod_t / area_ha, 4) if (prod_t is not None and area_ha and area_ha > 0) else None

        anomalies: List[str] = []
        dedup_key = (state_val.lower(), district_str.lower(), crop_raw_str.lower(), year_val, season_norm)
        is_duplicate = dedup_key in seen_keys
        if is_duplicate:
            duplicate_count += 1
            anomalies.append("duplicate_district_season_crop_year")
            if len(issue_objects) < 1000:
                issue_objects.append(
                    DataValidationIssueModel(
                        ingestion_run_id=run_row.id,
                        dataset_version_id=version_row.id,
                        severity="warning",
                        issue_code="duplicate_apy_key",
                        row_number=row_idx,
                        field_name="crop_year",
                        raw_value=f"{district_str}/{season_norm}/{crop_raw_str}/{year_val}",
                        message="Duplicate (district, season, crop, year) record detected and flagged.",
                    )
                )
        seen_keys.add(dedup_key)

        if area_ha is not None and area_ha < 0:
            anomalies.append("negative_area")
            area_ha = None
        if prod_t is not None and prod_t < 0:
            anomalies.append("negative_production")
            prod_t = None

        # Never treat source yield=0 as verified yield when production is missing!
        if prod_t is None and yield_t_ha == 0.0:
            anomalies.append("missing_production_with_zero_source_yield")
            yield_t_ha = None
            if len(issue_objects) < 1000:
                issue_objects.append(
                    DataValidationIssueModel(
                        ingestion_run_id=run_row.id,
                        dataset_version_id=version_row.id,
                        severity="warning",
                        issue_code="missing_production_with_zero_source_yield",
                        row_number=row_idx,
                        field_name="production_tonnes",
                        raw_value="null",
                        message="Production is missing while source yield is 0; yield normalized to NULL instead of assuming zero.",
                    )
                )
        elif yield_t_ha is not None and calc_yield is not None and abs(yield_t_ha - calc_yield) > max(0.25, 0.25 * calc_yield):
            anomalies.append("yield_production_area_discrepancy")

        if anomalies:
            anomaly_count += 1

        if crop_raw_str not in alias_cache:
            alias_cache[crop_raw_str] = resolve_crop_alias(db, crop_raw_str)
        alias_info = alias_cache[crop_raw_str]

        apy_objects.append(
            ApyObservationModel(
                dataset_version_id=version_row.id,
                ingestion_run_id=run_row.id,
                state_name=state_val,
                district_name=district_str,
                crop_name_raw=crop_raw_str,
                canonical_crop_code=alias_info["canonical_crop_code"],
                alias_resolution_status=alias_info["status"],
                crop_year=year_val,
                season_raw=season_raw_str,
                season_normalized=season_norm,
                raw_area=raw_area,
                raw_area_unit=area_unit,
                raw_production=raw_prod,
                raw_production_unit=production_unit,
                raw_yield=raw_yield,
                raw_yield_unit=yield_unit,
                raw_record_json=raw if len(rows) <= 2000 else None,
                area_hectares=area_ha,
                production_tonnes=prod_t,
                yield_tonnes_per_hectare=yield_t_ha,
                calculated_yield_tonnes_per_hectare=calc_yield,
                is_duplicate=is_duplicate,
                has_anomaly=bool(anomalies),
                anomaly_flags_json=anomalies or None,
                source_period=effective_period,
                source_last_updated=source_last_updated,
            )
        )
        ingested_count += 1

    db.bulk_save_objects(apy_objects)
    if issue_objects:
        db.bulk_save_objects(issue_objects)

    final_status = "completed_with_warnings" if (anomaly_count > 0 or duplicate_count > 0 or skipped_count > 0) else "completed"
    run_row.status = final_status
    run_row.records_ingested = ingested_count
    run_row.records_skipped = skipped_count
    run_row.duplicate_count = duplicate_count
    run_row.anomaly_count = anomaly_count
    run_row.completed_at = datetime.utcnow()
    run_row.metrics_json = {
        "distinct_districts": len({o.district_name for o in apy_objects}),
        "distinct_raw_crops": len({o.crop_name_raw for o in apy_objects}),
        "mapped_crops": sum(1 for o in apy_objects if o.alias_resolution_status == "mapped"),
        "ambiguous_or_unmapped_rows": sum(1 for o in apy_objects if o.alias_resolution_status != "mapped"),
    }

    version_row.status = "published" if publish_after_ingest else "ingested"
    if publish_after_ingest:
        version_row.published_at = datetime.utcnow()

    db.commit()
    return ApyIngestionSummary(
        source_id=src.id,
        dataset_version_id=version_row.id,
        ingestion_run_id=run_row.id,
        status=final_status,
        records_total=len(rows),
        records_ingested=ingested_count,
        duplicate_count=duplicate_count,
        anomaly_count=anomaly_count,
        is_stale=is_stale,
        freshness_note=freshness_note,
    )
