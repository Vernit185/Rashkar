"""Phase 5A Agronomic Evidence Activation service package."""

from cropnet.services.api.app.services.evidence_activation.sources_catalog import (
    ALLOWED_INSTITUTIONAL_DOMAINS,
    OFFICIAL_EVIDENCE_SOURCES,
    PDKV_SOURCE_ZONES,
    PRIORITY_CROP_COHORT,
    VIDARBHA_BATCH1_PRIORITY_CROPS,
    VIDARBHA_DISTRICTS,
    check_source_licence_eligibility,
    seed_official_evidence_sources,
)
from cropnet.services.api.app.services.evidence_activation.url_ingestor import (
    AllowlistSecurityError,
    ControlledUrlIngestionError,
    ingest_official_source_bytes,
    ingest_official_source_url,
    validate_allowlisted_url,
)
from cropnet.services.api.app.services.evidence_activation.governance import (
    EvidenceActivationError,
    compute_activation_readiness,
    get_document_page_preview,
    list_activation_candidates,
    review_activation_candidate,
    update_source_licence_status,
)
from cropnet.services.api.app.services.evidence_activation.vidarbha_batch import (
    VIDARBHA_BATCH1_SOURCE_KEYS,
    discover_icar_crida_maharashtra_links,
    discover_pdkv_agresco_links,
    run_vidarbha_evidence_batch,
)

__all__ = [
    "ALLOWED_INSTITUTIONAL_DOMAINS",
    "OFFICIAL_EVIDENCE_SOURCES",
    "PDKV_SOURCE_ZONES",
    "PRIORITY_CROP_COHORT",
    "VIDARBHA_BATCH1_PRIORITY_CROPS",
    "VIDARBHA_BATCH1_SOURCE_KEYS",
    "VIDARBHA_DISTRICTS",
    "AllowlistSecurityError",
    "ControlledUrlIngestionError",
    "EvidenceActivationError",
    "check_source_licence_eligibility",
    "seed_official_evidence_sources",
    "validate_allowlisted_url",
    "ingest_official_source_url",
    "ingest_official_source_bytes",
    "review_activation_candidate",
    "update_source_licence_status",
    "get_document_page_preview",
    "list_activation_candidates",
    "compute_activation_readiness",
    "discover_pdkv_agresco_links",
    "discover_icar_crida_maharashtra_links",
    "run_vidarbha_evidence_batch",
]
