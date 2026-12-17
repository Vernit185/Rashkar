"""Honest subject- and geography-level data readiness reporting."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List
from sqlalchemy.orm import Session

from cropnet.services.api.app.models.data_foundation import (
    AgriculturalEvidenceCandidateModel,
    ApyObservationModel,
    ClimateObservationRecordModel,
    CropAliasMappingModel,
    DatasetVersionModel,
    DataSourceRegistryModel,
    DataValidationIssueModel,
    SoilLayerObservationRecordModel,
)
from cropnet.services.api.app.models.geospatial import (
    AdministrativeBoundaryModel,
    AgroClimaticZoneModel,
    SoilMappingUnitModel,
    SpatialDatasetRegistryModel,
)
from cropnet.services.api.app.services.data_foundation.university_evidence import (
    ensure_default_institutional_sources,
)


def compute_data_readiness_report(db: Session) -> Dict[str, Any]:
    """Compute transparent readiness report across agricultural subjects without claiming unverified statewide coverage."""
    ensure_default_institutional_sources(db)

    sources = db.query(DataSourceRegistryModel).all()
    versions = db.query(DatasetVersionModel).all()
    versions_by_source: Dict[str, List[DatasetVersionModel]] = {}
    for v in versions:
        versions_by_source.setdefault(v.source_id, []).append(v)

    # 1. APY Statistics readiness
    apy_count = db.query(ApyObservationModel).count()
    apy_districts = db.query(ApyObservationModel.district_name).distinct().count()
    apy_versions = (
        db.query(DatasetVersionModel)
        .join(DataSourceRegistryModel, DatasetVersionModel.source_id == DataSourceRegistryModel.id)
        .filter(DataSourceRegistryModel.source_category == "apy_statistics")
        .all()
    )
    apy_stale = any(v.is_stale for v in apy_versions)
    apy_status = (
        "missing"
        if apy_count == 0
        else ("stale" if apy_stale else ("ready" if apy_districts >= 36 else "partial"))
    )

    # 2. Crop Alias readiness
    aliases_approved = db.query(CropAliasMappingModel).filter(CropAliasMappingModel.mapping_status == "approved").count()
    aliases_ambiguous = (
        db.query(CropAliasMappingModel).filter(CropAliasMappingModel.mapping_status == "ambiguous_review_required").count()
    )

    # 3. University / ICAR Evidence Lifecycle readiness
    cand_total = db.query(AgriculturalEvidenceCandidateModel).count()
    cand_approved = (
        db.query(AgriculturalEvidenceCandidateModel)
        .filter(AgriculturalEvidenceCandidateModel.review_status == "approved")
        .count()
    )
    cand_pending = (
        db.query(AgriculturalEvidenceCandidateModel)
        .filter(AgriculturalEvidenceCandidateModel.review_status.in_(("imported", "extracted", "pending_review")))
        .count()
    )
    cand_rejected = (
        db.query(AgriculturalEvidenceCandidateModel)
        .filter(AgriculturalEvidenceCandidateModel.review_status == "rejected")
        .count()
    )
    univ_status = (
        "ready"
        if cand_approved > 0 and cand_pending == 0
        else ("pending_review" if cand_pending > 0 or cand_total > 0 else "missing")
    )

    # 4. Spatial coverage readiness (reusing Phase 1 tables)
    admin_districts = (
        db.query(AdministrativeBoundaryModel.district_name)
        .filter(AdministrativeBoundaryModel.is_verified.is_(True), AdministrativeBoundaryModel.district_name.isnot(None))
        .distinct()
        .count()
    )
    acz_codes = (
        db.query(AgroClimaticZoneModel.zone_code)
        .filter(AgroClimaticZoneModel.is_verified.is_(True))
        .distinct()
        .count()
    )
    smu_count = db.query(SoilMappingUnitModel).filter(SoilMappingUnitModel.is_verified.is_(True)).count()

    # 5. Soil & Climate records
    soil_records = db.query(SoilLayerObservationRecordModel).count()
    climate_records = db.query(ClimateObservationRecordModel).count()
    issue_errors = db.query(DataValidationIssueModel).filter(DataValidationIssueModel.severity == "error").count()
    issue_warnings = db.query(DataValidationIssueModel).filter(DataValidationIssueModel.severity == "warning").count()

    subjects = [
        {
            "subject": "apy_statistics",
            "status": apy_status,
            "geography_coverage": f"{apy_districts} districts in Maharashtra" if apy_districts else "None loaded",
            "statewide_coverage": apy_districts >= 36,
            "record_count": apy_count,
            "stale": apy_stale,
            "freshness_note": next((v.freshness_note for v in apy_versions if v.freshness_note), None),
            "licence_status": "verified_reusable" if apy_count else "available",
        },
        {
            "subject": "crop_aliases",
            "status": "partial" if aliases_ambiguous > 0 else ("ready" if aliases_approved > 0 else "missing"),
            "geography_coverage": "Maharashtra (Marathi/Hindi/English)",
            "statewide_coverage": True,
            "approved_aliases": aliases_approved,
            "pending_ambiguous_aliases": aliases_ambiguous,
            "licence_status": "verified_reusable",
        },
        {
            "subject": "university_and_icar_evidence",
            "status": univ_status,
            "geography_coverage": "Regional (MPKV, PDKV, VNMKV, BSKKV, ICAR)",
            "statewide_coverage": False,
            "total_candidates": cand_total,
            "approved_count": cand_approved,
            "pending_review_count": cand_pending,
            "rejected_count": cand_rejected,
            "licence_status": "access_pending",
        },
        {
            "subject": "soil_layers",
            "status": "partial" if soil_records > 0 else "access_pending",
            "geography_coverage": "Global 250m SoilGrids predictions available; ICAR-NBSS&LUP BHOOMI restricted (HTTP 403)",
            "statewide_coverage": False,
            "record_count": soil_records,
            "vector_soil_mapping_units": smu_count,
            "licence_status": "mixed (SoilGrids CC BY 4.0; BHOOMI access_pending)",
        },
        {
            "subject": "climate_history",
            "status": "partial" if climate_records > 0 else "missing",
            "geography_coverage": "Gridded coordinate-based NASA POWER; IMD historical sowing access_pending",
            "statewide_coverage": False,
            "record_count": climate_records,
            "licence_status": "mixed (NASA POWER open; IMD access_pending)",
        },
        {
            "subject": "spatial_boundaries_and_zones",
            "status": "ready" if (admin_districts >= 36 and acz_codes == 9) else ("partial" if (admin_districts > 0 or acz_codes > 0) else "missing"),
            "geography_coverage": f"{admin_districts} verified districts, {acz_codes}/9 agro-climatic zones",
            "statewide_coverage": admin_districts >= 36 and acz_codes == 9,
            "verified_districts": admin_districts,
            "verified_agro_climatic_zones": acz_codes,
            "registered_spatial_datasets": db.query(SpatialDatasetRegistryModel).count(),
            "licence_status": "access_pending" if (admin_districts == 0 and acz_codes == 0) else "verified_reusable",
        },
    ]

    source_summaries = []
    for s in sources:
        s_vers = versions_by_source.get(s.id, [])
        source_summaries.append(
            {
                "source_key": s.source_key,
                "source_name": s.source_name,
                "publisher": s.publisher,
                "source_category": s.source_category,
                "geographic_coverage": s.geographic_coverage,
                "temporal_resolution": s.temporal_resolution,
                "spatial_resolution": s.spatial_resolution,
                "licence_name": s.licence_name,
                "licence_status": s.licence_status,
                "access_status": s.access_status,
                "redistribution_allowed": s.redistribution_allowed,
                "versions_count": len(s_vers),
                "latest_version": s_vers[-1].version_label if s_vers else None,
                "latest_status": s_vers[-1].status if s_vers else s.access_status,
            }
        )

    return {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "subjects": subjects,
        "sources": source_summaries,
        "validation_summary": {
            "error_count": issue_errors,
            "warning_count": issue_warnings,
        },
    }
