"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  FileSearch,
  Globe,
  Loader2,
  ShieldAlert,
  ShieldCheck,
  Upload,
  XCircle,
} from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { evidenceActivationApi } from "@/lib/api/client";
import type {
  ActivationCandidate,
  ActivationReadinessReport,
  DocumentPreviewResponse,
  IngestedSourceDocument,
  OfficialEvidenceSource,
} from "@/lib/api/types";

export default function AdminEvidenceReviewPage() {
  const [sources, setSources] = useState<OfficialEvidenceSource[]>([]);
  const [documents, setDocuments] = useState<IngestedSourceDocument[]>([]);
  const [candidates, setCandidates] = useState<ActivationCandidate[]>([]);
  const [readiness, setReadiness] = useState<ActivationReadinessReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  // Filters for candidate review
  const [cropFilter, setCropFilter] = useState("");
  const [institutionFilter, setInstitutionFilter] = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [districtFilter, setDistrictFilter] = useState("");
  const [zoneFilter, setZoneFilter] = useState("");
  const [seasonFilter, setSeasonFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("pending_review");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [languageFilter, setLanguageFilter] = useState("");

  // Preview & review state
  const [previewDoc, setPreviewDoc] = useState<DocumentPreviewResponse | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [reviewReasons, setReviewReasons] = useState<Record<string, string>>({});
  const [reviewZones, setReviewZones] = useState<Record<string, string>>({});
  const [reviewTiers, setReviewTiers] = useState<Record<string, "tier_1" | "tier_2" | "tier_3">>({});
  const [rightsInputs, setRightsInputs] = useState<
    Record<
      string,
      {
        rights_status: string;
        licence_url: string;
        permission_evidence: string;
        permitted_use: string;
        rights_expiry_date: string;
        commercial_use_allowed: boolean;
        resolve_conflict: boolean;
        reason: string;
      }
    >
  >({});
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const [srcs, docs, cands, ready] = await Promise.all([
        evidenceActivationApi.listSources(),
        evidenceActivationApi.listDocuments(),
        evidenceActivationApi.listCandidates({
          crop: cropFilter || undefined,
          institution: institutionFilter || undefined,
          source_key: sourceFilter || undefined,
          district: districtFilter || undefined,
          zone_code: zoneFilter || undefined,
          season: seasonFilter || undefined,
          review_status: statusFilter || undefined,
          evidence_category: categoryFilter || undefined,
          language_code: languageFilter || undefined,
        }),
        evidenceActivationApi.getReadiness(),
      ]);
      setSources(srcs);
      setDocuments(docs);
      setCandidates(cands);
      setReadiness(ready);
    } catch (err: any) {
      setError(err?.message || "Admin access is required to view or manage evidence activation.");
    } finally {
      setLoading(false);
    }
  }, [
    cropFilter,
    institutionFilter,
    sourceFilter,
    districtFilter,
    zoneFilter,
    seasonFilter,
    statusFilter,
    categoryFilter,
    languageFilter,
  ]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleIngestUrl = async (sourceKey: string) => {
    try {
      setBusyId(sourceKey);
      setError(null);
      setActionMsg(null);
      const res = await evidenceActivationApi.ingestSourceUrl(sourceKey);
      setActionMsg(
        `Source '${sourceKey}': ${res.status} (${res.candidates_extracted ?? 0} candidate facts extracted; pending human review).`
      );
      await loadAll();
    } catch (err: any) {
      setError(err?.message || `URL ingestion failed for ${sourceKey}.`);
    } finally {
      setBusyId(null);
    }
  };

  const handleRunVidarbhaBatch = async (resumeFailedOnly: boolean) => {
    try {
      setBusyId(resumeFailedOnly ? "vidarbha_resume" : "vidarbha_batch");
      setError(null);
      setActionMsg(null);
      const res = await evidenceActivationApi.runVidarbhaBatch({ resume_failed_only: resumeFailedOnly });
      setActionMsg(
        `Vidarbha Batch 1: ${res.succeeded_count} succeeded, ${res.deduplicated_count} deduplicated, ${res.failed_count} failed (${res.total_candidates_extracted} candidate facts extracted).`
      );
      await loadAll();
    } catch (err: any) {
      setError(err?.message || "Vidarbha Batch 1 run failed.");
    } finally {
      setBusyId(null);
    }
  };

  const handleVerifyRights = async (sourceKey: string) => {
    const draft = rightsInputs[sourceKey];
    const reason = (draft?.reason || "").trim();
    if (!reason) {
      setError("Enter a verification explanation before updating source rights.");
      return;
    }
    try {
      setBusyId(`rights_${sourceKey}`);
      setError(null);
      setActionMsg(null);
      const res = await evidenceActivationApi.verifySourceRights(sourceKey, {
        rights_status: (draft?.rights_status || "permission_pending") as any,
        action: draft?.rights_status === "permission_denied" ? "reject_rights" : "approve_rights",
        reason,
        licence_url: draft?.licence_url || undefined,
        permission_evidence: draft?.permission_evidence || undefined,
        permitted_use: draft?.permitted_use || undefined,
        rights_expiry_date: draft?.rights_expiry_date || undefined,
        commercial_use_allowed: draft?.commercial_use_allowed ?? false,
        resolve_conflict: draft?.resolve_conflict ?? false,
      });
      setActionMsg(`Rights updated for '${sourceKey}': status='${res.rights_status}'.`);
      await loadAll();
    } catch (err: any) {
      setError(err?.message || `Rights verification failed for ${sourceKey}.`);
    } finally {
      setBusyId(null);
    }
  };

  const handleOpenPreview = async (documentId: string, pageRef?: string) => {
    try {
      setLoadingPreview(true);
      const pageMatch = pageRef ? pageRef.match(/Page\s+(\d+)/i) : null;
      const pageNum = pageMatch ? Number(pageMatch[1]) : undefined;
      const res = await evidenceActivationApi.previewDocument(documentId, pageNum);
      setPreviewDoc(res);
    } catch (err: any) {
      setPreviewDoc({
        document_id: documentId,
        document_title: "Unavailable",
        publisher_institution: "",
        licence_status: "unknown",
        preview_available: false,
        unavailable_reason: err?.message || "Document preview unavailable.",
        page_count: 0,
        pages: [],
      });
    } finally {
      setLoadingPreview(false);
    }
  };

  const handleReviewAction = async (
    candidateId: string,
    action: "approve" | "reject" | "request_correction"
  ) => {
    const reason = (reviewReasons[candidateId] || "").trim();
    if (!reason) {
      setError("Enter a reviewer reason before approving, rejecting, or requesting correction.");
      return;
    }
    try {
      setBusyId(candidateId);
      setError(null);
      setActionMsg(null);
      const res = await evidenceActivationApi.reviewCandidate(candidateId, {
        action,
        reason,
        evidence_tier: reviewTiers[candidateId],
        reviewed_zone_code: reviewZones[candidateId] || undefined,
      });
      setActionMsg(`Candidate ${candidateId}: status updated to '${res.review_status}'.`);
      await loadAll();
    } catch (err: any) {
      setError(err?.message || `Review action '${action}' blocked.`);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-7">
      <PageHeader
        eyebrow="Restricted Admin Workspace"
        title="Agronomic Evidence Activation & Review"
        description="Official university & ICAR source governance, page-level PDF/OCR verification, source licensing gates, and Phase 4 eligibility completeness."
        backHref="/advisory"
      />

      {error && (
        <div className="rounded-xl bg-red-50 p-4 text-xs text-red-900 border border-red-200 flex items-start gap-3">
          <AlertCircle size={17} className="shrink-0 text-red-600 mt-0.5" />
          <p>{error}</p>
        </div>
      )}

      {actionMsg && (
        <div className="rounded-xl bg-[#eef7ee] p-4 text-xs text-forest border border-leaf/30 flex items-start gap-3">
          <CheckCircle2 size={17} className="shrink-0 text-leaf mt-0.5" />
          <p>{actionMsg}</p>
        </div>
      )}

      <Tabs defaultValue="candidates" className="space-y-6">
        <TabsList>
          <TabsTrigger value="candidates">Candidate Review & Preview ({candidates.length})</TabsTrigger>
          <TabsTrigger value="sources">Official Sources ({sources.length})</TabsTrigger>
          <TabsTrigger value="readiness">Crop & Zone Readiness</TabsTrigger>
        </TabsList>

        {/* ── TAB 1: CANDIDATE EVIDENCE REVIEW + DOCUMENT PREVIEW ── */}
        <TabsContent value="candidates" className="space-y-5">
          <Card className="border-line">
            <CardContent className="p-4 grid gap-3 sm:grid-cols-4">
              <Input
                placeholder="Filter Crop (e.g. soybean)"
                value={cropFilter}
                onChange={(e) => setCropFilter(e.target.value)}
                className="text-xs h-9"
              />
              <Input
                placeholder="Filter Institution (e.g. ICAR, MPKV)"
                value={institutionFilter}
                onChange={(e) => setInstitutionFilter(e.target.value)}
                className="text-xs h-9"
              />
              <Input
                placeholder="Filter District (e.g. Akola)"
                value={districtFilter}
                onChange={(e) => setDistrictFilter(e.target.value)}
                className="text-xs h-9"
              />
              <Input
                placeholder="Filter ACZ (e.g. AR, SC)"
                value={zoneFilter}
                onChange={(e) => setZoneFilter(e.target.value)}
                className="text-xs h-9"
              />
              <Input
                placeholder="Filter Source Key"
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value)}
                className="text-xs h-9"
              />
              <Input
                placeholder="Filter Season (e.g. kharif)"
                value={seasonFilter}
                onChange={(e) => setSeasonFilter(e.target.value)}
                className="text-xs h-9"
              />
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="h-9 rounded-md border border-line bg-white px-3 text-xs"
              >
                <option value="">All Review Statuses</option>
                <option value="pending_review">pending_review</option>
                <option value="extracted">extracted (correction requested)</option>
                <option value="approved">approved</option>
                <option value="rejected">rejected</option>
              </select>
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="h-9 rounded-md border border-line bg-white px-3 text-xs"
              >
                <option value="">All Categories</option>
                <option value="baseline_recommendation">Baseline Recommendation</option>
                <option value="contingency_plan">Contingency Plan (CRIDA)</option>
              </select>
              <select
                value={languageFilter}
                onChange={(e) => setLanguageFilter(e.target.value)}
                className="h-9 rounded-md border border-line bg-white px-3 text-xs"
              >
                <option value="">All Languages</option>
                <option value="en">English (en)</option>
                <option value="mr">Marathi (mr)</option>
              </select>
              <Button variant="outline" size="sm" onClick={loadAll} className="h-9 text-xs">
                Apply Filters
              </Button>
            </CardContent>
          </Card>

          <div className="grid gap-5 lg:grid-cols-12">
            <div className="lg:col-span-7 space-y-4">
              {loading ? (
                <div className="flex items-center gap-2 text-xs text-muted p-4">
                  <Loader2 size={15} className="animate-spin" /> Loading evidence candidates...
                </div>
              ) : candidates.length === 0 ? (
                <Card className="border-line">
                  <CardContent className="p-6 text-xs text-muted">
                    No candidate facts match the selected filters.
                  </CardContent>
                </Card>
              ) : (
                candidates.map((cand) => (
                  <Card key={cand.id} className="border-line">
                    <CardContent className="p-5 space-y-3">
                      <div className="flex items-start justify-between gap-2 border-b border-line pb-2">
                        <div>
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-sm font-extrabold text-ink">
                              {cand.canonical_crop_code || cand.crop_name_raw || "Unresolved Crop"}
                            </span>
                            {cand.candidate_fact_type && (
                              <Badge variant="outline" className="text-[10px]">{cand.candidate_fact_type}</Badge>
                            )}
                            {cand.evidence_category === "contingency_plan" ? (
                              <Badge className="text-[10px] bg-amber-100 text-amber-900 border-0">
                                contingency_plan (isolated)
                              </Badge>
                            ) : (
                              <Badge className="text-[10px] bg-emerald-50 text-emerald-800 border-0">
                                baseline
                              </Badge>
                            )}
                            {cand.language_code && (
                              <Badge variant="outline" className="text-[10px] uppercase">
                                {cand.language_code}
                              </Badge>
                            )}
                            <Badge className="text-[10px] bg-slate-100 text-slate-800 border-0">
                              {cand.review_status}
                            </Badge>
                          </div>
                          <p className="text-[11px] text-muted mt-0.5">
                            {cand.document_title} · <strong>{cand.page_or_table_ref}</strong> · {cand.extraction_method}
                          </p>
                        </div>
                        <Badge
                          variant={cand.operationally_eligible && cand.licence_status === "verified_reusable" ? "default" : "outline"}
                          className="text-[10px]"
                        >
                          Rights: {cand.rights_status || cand.licence_status}
                        </Badge>
                      </div>

                      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-[11px]">
                        <div>
                          <span className="text-muted block">Value / Unit</span>
                          <strong className="text-ink">
                            {cand.extracted_value_raw || cand.variety || "—"} {cand.extracted_unit || ""}
                          </strong>
                        </div>
                        <div>
                          <span className="text-muted block">Geography Scope</span>
                          <strong className="text-ink">
                            {cand.agro_climatic_zone_code ||
                              cand.source_region_zone ||
                              cand.district_applicability ||
                              cand.geography_original ||
                              "Unverified"}
                          </strong>
                          {cand.taluka_exceptions && (
                            <span className="block text-[10px] text-amber-800">{cand.taluka_exceptions}</span>
                          )}
                        </div>
                        <div>
                          <span className="text-muted block">Tier & Temporal</span>
                          <strong className="text-ink">
                            {cand.evidence_tier} · {cand.temporal_status}
                          </strong>
                        </div>
                      </div>

                      {(cand.blocked_approval_reason ||
                        cand.rights_conflict_flag ||
                        cand.contains_third_party_material ||
                        cand.ai_generated_fraction_note ||
                        cand.ambiguous_crop_flag ||
                        cand.missing_unit_flag ||
                        cand.uncertain_geography_flag ||
                        (cand.conflict_flags && cand.conflict_flags.length > 0)) && (
                        <div className="rounded-lg bg-amber-50 border border-amber-200 p-2.5 text-[11px] text-amber-900 space-y-0.5">
                          {cand.blocked_approval_reason && (
                            <p><strong>Blocked from operational approval:</strong> {cand.blocked_approval_reason}</p>
                          )}
                          {cand.rights_conflict_flag && <p>• Unresolved source rights metadata conflict</p>}
                          {cand.contains_third_party_material && (
                            <p>• Third-party material notice: {cand.third_party_rights_note || "Verify external ownership"}</p>
                          )}
                          {cand.ai_generated_fraction_note && <p>• Provenance notice: {cand.ai_generated_fraction_note}</p>}
                          {cand.rights_expiry_date && <p>• Rights expiry: {cand.rights_expiry_date}</p>}
                          {cand.ambiguous_crop_flag && <p>• Ambiguous or unresolved crop identity</p>}
                          {cand.missing_unit_flag && <p>• Missing explicit numeric unit</p>}
                          {cand.uncertain_geography_flag && <p>• Uncertain geographic applicability</p>}
                          {cand.conflict_flags?.map((cf, i) => (
                            <p key={i}>• Conflict: {cf}</p>
                          ))}
                        </div>
                      )}

                      <div className="rounded-lg bg-canvas border border-line p-3 text-xs text-ink/85">
                        <span className="block text-[10px] font-bold uppercase text-muted mb-1">Supporting Passage</span>
                        {cand.supporting_passage}
                      </div>

                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => handleOpenPreview(cand.document_id, cand.page_or_table_ref)}
                          className="text-xs h-8 gap-1.5"
                        >
                          <FileSearch size={13} /> Preview Page
                        </Button>
                        {cand.source_url && (
                          <a
                            href={cand.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-xs text-forest font-semibold hover:underline"
                          >
                            Official URL <ExternalLink size={12} />
                          </a>
                        )}
                      </div>

                      {cand.review_status !== "approved" && (
                        <div className="pt-2 border-t border-line/70 space-y-2">
                          <div className="grid gap-2 sm:grid-cols-3">
                            <Input
                              placeholder="Reviewer reason (required)"
                              value={reviewReasons[cand.id] ?? ""}
                              onChange={(e) => setReviewReasons((p) => ({ ...p, [cand.id]: e.target.value }))}
                              className="text-xs h-8 sm:col-span-2"
                            />
                            <select
                              value={reviewTiers[cand.id] || (cand.evidence_tier as any) || "tier_2"}
                              onChange={(e) =>
                                setReviewTiers((p) => ({ ...p, [cand.id]: e.target.value as any }))
                              }
                              className="h-8 rounded-md border border-line bg-white px-2 text-xs"
                            >
                              <option value="tier_1">tier_1 (Authoritative)</option>
                              <option value="tier_2">tier_2 (Supplementary)</option>
                              <option value="tier_3">tier_3 (Exploratory)</option>
                            </select>
                          </div>
                          <div className="flex flex-wrap gap-2 items-center">
                            <Input
                              placeholder="Optional ACZ override (e.g. AR)"
                              value={reviewZones[cand.id] ?? ""}
                              onChange={(e) => setReviewZones((p) => ({ ...p, [cand.id]: e.target.value }))}
                              className="text-xs h-8 w-48"
                            />
                            <Button
                              size="sm"
                              disabled={busyId === cand.id}
                              onClick={() => handleReviewAction(cand.id, "approve")}
                              className="bg-forest text-white text-xs h-8 gap-1"
                            >
                              <ShieldCheck size={13} /> Approve
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busyId === cand.id}
                              onClick={() => handleReviewAction(cand.id, "request_correction")}
                              className="text-xs h-8"
                            >
                              Request Correction
                            </Button>
                            <Button
                              size="sm"
                              variant="destructive"
                              disabled={busyId === cand.id}
                              onClick={() => handleReviewAction(cand.id, "reject")}
                              className="text-xs h-8 gap-1"
                            >
                              <XCircle size={13} /> Reject
                            </Button>
                          </div>
                        </div>
                      )}
                    </CardContent>
                  </Card>
                ))
              )}
            </div>

            {/* Side Document Page Preview */}
            <div className="lg:col-span-5">
              <Card className="border-line sticky top-6">
                <CardContent className="p-5 space-y-3">
                  <div className="flex items-center justify-between border-b border-line pb-2">
                    <h3 className="text-sm font-extrabold text-ink">Source Document Page Preview</h3>
                    {previewDoc?.source_url && (
                      <a
                        href={previewDoc.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-[11px] text-forest hover:underline flex items-center gap-1"
                      >
                        Official Source <ExternalLink size={11} />
                      </a>
                    )}
                  </div>

                  {loadingPreview ? (
                    <div className="flex items-center gap-2 text-xs text-muted py-6">
                      <Loader2 size={14} className="animate-spin" /> Loading document page preview...
                    </div>
                  ) : !previewDoc ? (
                    <p className="text-xs text-muted py-6">
                      Select "Preview Page" on any extracted candidate to inspect the original PDF page or source URL text alongside the candidate.
                    </p>
                  ) : !previewDoc.preview_available ? (
                    <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
                      <strong>Document Preview Unavailable:</strong> {previewDoc.unavailable_reason}
                    </div>
                  ) : (
                    <div className="space-y-3 max-h-[600px] overflow-y-auto">
                      <div className="text-[11px] text-muted">
                        <strong>{previewDoc.document_title}</strong> ({previewDoc.publisher_institution}) · Licence:{" "}
                        {previewDoc.licence_status}
                      </div>
                      {previewDoc.pages.map((pg) => (
                        <div key={pg.page_number} className="rounded-lg border border-line bg-canvas p-3 space-y-1">
                          <div className="flex items-center justify-between text-[10px] font-bold text-muted">
                            <span>Page {pg.page_number}</span>
                            <span>{pg.extraction_mode || "native_text"}</span>
                          </div>
                          <pre className="whitespace-pre-wrap text-[11px] font-sans text-ink/90 leading-relaxed">
                            {pg.text}
                          </pre>
                        </div>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>
        </TabsContent>

        {/* ── TAB 2: OFFICIAL SOURCES & ALLOWLISTED INGESTION ── */}
        <TabsContent value="sources" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-white p-4">
            <div className="text-xs text-ink">
              <strong>Vidarbha Evidence Batch 1:</strong> PDKV Joint AGRESCO (EN/MR) + ICAR-CRIDA Maharashtra Contingency Sources
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                disabled={busyId !== null}
                onClick={() => handleRunVidarbhaBatch(false)}
                className="bg-forest text-white text-xs h-8"
              >
                Run Vidarbha Batch 1
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busyId !== null}
                onClick={() => handleRunVidarbhaBatch(true)}
                className="text-xs h-8"
              >
                Resume Failed Sources Only
              </Button>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            {sources.map((src) => (
              <Card key={src.source_key} className="border-line">
                <CardContent className="p-5 space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-extrabold text-ink">
                        {src.source_name}{" "}
                        {src.language_code && (
                          <span className="ml-1 text-[10px] font-semibold uppercase text-muted">
                            [{src.language_code}]
                          </span>
                        )}
                      </h3>
                      <p className="text-xs text-muted">{src.publisher}</p>
                    </div>
                    <Badge
                      variant={src.operational_licence_eligible ? "default" : "outline"}
                      className="text-[10px]"
                    >
                      {src.licence_status}
                    </Badge>
                  </div>
                  <div className="text-[11px] text-ink/80 space-y-1">
                    <p><strong>Scope:</strong> {src.geographic_coverage}</p>
                    <p><strong>Rights Holder:</strong> {src.rights_holder || src.publisher}</p>
                    <p>
                      <strong>Rights State:</strong> {src.rights_status || src.licence_status} ·{" "}
                      <strong>Commercial Use:</strong> {src.commercial_use_allowed ? "Allowed" : "Restricted/No"}
                      {src.rights_expiry_date ? ` · Expiry: ${src.rights_expiry_date}` : ""}
                    </p>
                    <p><strong>Attribution:</strong> {src.attribution_requirements || src.attribution_requirement || "Required"}</p>
                    <p><strong>Versions Ingested:</strong> {src.versions_count} · Status: {src.ingestion_status}</p>
                    {src.rights_conflict_flag && (
                      <p className="rounded bg-amber-50 border border-amber-200 p-2 text-amber-900">
                        <strong>Rights Conflict:</strong> {src.rights_conflict_notes || "Conflicting repository licence metadata."}
                      </p>
                    )}
                    {src.third_party_materials_restricted && (
                      <p className="text-amber-800">
                        <strong>Third-Party Material Notice:</strong> {src.third_party_materials_notes}
                      </p>
                    )}
                    {src.permission_evidence && (
                      <p className="text-ink/70"><strong>Permission Evidence:</strong> {src.permission_evidence}</p>
                    )}
                    {src.last_ingestion_error && (
                      <p className="text-red-700 font-medium">
                        <strong>Last Error:</strong> {src.last_ingestion_error}
                      </p>
                    )}
                    <p className="text-muted">{src.operational_licence_note}</p>
                  </div>
                  <div className="rounded-lg border border-line/80 bg-canvas p-3 space-y-2 text-[11px]">
                    <strong className="block text-ink">Admin Rights & Permission Verification</strong>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <select
                        value={rightsInputs[src.source_key]?.rights_status ?? (src.rights_status || "permission_pending")}
                        onChange={(e) =>
                          setRightsInputs((p) => ({
                            ...p,
                            [src.source_key]: {
                              rights_status: e.target.value,
                              licence_url: p[src.source_key]?.licence_url ?? (src.licence_url || ""),
                              permission_evidence: p[src.source_key]?.permission_evidence ?? (src.permission_evidence || ""),
                              permitted_use: p[src.source_key]?.permitted_use ?? (src.permitted_use || ""),
                              rights_expiry_date: p[src.source_key]?.rights_expiry_date ?? (src.rights_expiry_date || ""),
                              commercial_use_allowed: p[src.source_key]?.commercial_use_allowed ?? Boolean(src.commercial_use_allowed),
                              resolve_conflict: p[src.source_key]?.resolve_conflict ?? false,
                              reason: p[src.source_key]?.reason ?? "",
                            },
                          }))
                        }
                        className="h-8 rounded-md border border-line bg-white px-2 text-xs"
                      >
                        <option value="unverified">unverified</option>
                        <option value="permission_pending">permission_pending</option>
                        <option value="permission_granted">permission_granted</option>
                        <option value="restricted_noncommercial">restricted_noncommercial</option>
                        <option value="permission_denied">permission_denied</option>
                        <option value="expired">expired</option>
                        <option value="superseded">superseded</option>
                      </select>
                      <Input
                        placeholder="Licence URL or authorization ref"
                        value={rightsInputs[src.source_key]?.licence_url ?? (src.licence_url || "")}
                        onChange={(e) =>
                          setRightsInputs((p) => ({
                            ...p,
                            [src.source_key]: {
                              ...(p[src.source_key] || {
                                rights_status: src.rights_status || "permission_pending",
                                permission_evidence: src.permission_evidence || "",
                                permitted_use: src.permitted_use || "",
                                rights_expiry_date: src.rights_expiry_date || "",
                                commercial_use_allowed: Boolean(src.commercial_use_allowed),
                                resolve_conflict: false,
                                reason: "",
                              }),
                              licence_url: e.target.value,
                            },
                          }))
                        }
                        className="h-8 text-xs"
                      />
                      <Input
                        placeholder="Written permission reference / PDF quote"
                        value={rightsInputs[src.source_key]?.permission_evidence ?? (src.permission_evidence || "")}
                        onChange={(e) =>
                          setRightsInputs((p) => ({
                            ...p,
                            [src.source_key]: {
                              ...(p[src.source_key] || {
                                rights_status: src.rights_status || "permission_pending",
                                licence_url: src.licence_url || "",
                                permitted_use: src.permitted_use || "",
                                rights_expiry_date: src.rights_expiry_date || "",
                                commercial_use_allowed: Boolean(src.commercial_use_allowed),
                                resolve_conflict: false,
                                reason: "",
                              }),
                              permission_evidence: e.target.value,
                            },
                          }))
                        }
                        className="h-8 text-xs sm:col-span-2"
                      />
                      <Input
                        placeholder="Permitted use scope"
                        value={rightsInputs[src.source_key]?.permitted_use ?? (src.permitted_use || "")}
                        onChange={(e) =>
                          setRightsInputs((p) => ({
                            ...p,
                            [src.source_key]: {
                              ...(p[src.source_key] || {
                                rights_status: src.rights_status || "permission_pending",
                                licence_url: src.licence_url || "",
                                permission_evidence: src.permission_evidence || "",
                                rights_expiry_date: src.rights_expiry_date || "",
                                commercial_use_allowed: Boolean(src.commercial_use_allowed),
                                resolve_conflict: false,
                                reason: "",
                              }),
                              permitted_use: e.target.value,
                            },
                          }))
                        }
                        className="h-8 text-xs"
                      />
                      <Input
                        type="date"
                        value={rightsInputs[src.source_key]?.rights_expiry_date ?? (src.rights_expiry_date || "")}
                        onChange={(e) =>
                          setRightsInputs((p) => ({
                            ...p,
                            [src.source_key]: {
                              ...(p[src.source_key] || {
                                rights_status: src.rights_status || "permission_pending",
                                licence_url: src.licence_url || "",
                                permission_evidence: src.permission_evidence || "",
                                permitted_use: src.permitted_use || "",
                                commercial_use_allowed: Boolean(src.commercial_use_allowed),
                                resolve_conflict: false,
                                reason: "",
                              }),
                              rights_expiry_date: e.target.value,
                            },
                          }))
                        }
                        className="h-8 text-xs"
                      />
                      <Input
                        placeholder="Admin audit explanation (required)"
                        value={rightsInputs[src.source_key]?.reason ?? ""}
                        onChange={(e) =>
                          setRightsInputs((p) => ({
                            ...p,
                            [src.source_key]: {
                              ...(p[src.source_key] || {
                                rights_status: src.rights_status || "permission_pending",
                                licence_url: src.licence_url || "",
                                permission_evidence: src.permission_evidence || "",
                                permitted_use: src.permitted_use || "",
                                rights_expiry_date: src.rights_expiry_date || "",
                                commercial_use_allowed: Boolean(src.commercial_use_allowed),
                                resolve_conflict: false,
                              }),
                              reason: e.target.value,
                            },
                          }))
                        }
                        className="h-8 text-xs sm:col-span-2"
                      />
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busyId === `rights_${src.source_key}`}
                      onClick={() => handleVerifyRights(src.source_key)}
                      className="text-xs h-8"
                    >
                      Save Rights Verification
                    </Button>
                  </div>
                  <div className="flex flex-wrap gap-2 pt-1">
                    <Button
                      size="sm"
                      disabled={busyId === src.source_key}
                      onClick={() => handleIngestUrl(src.source_key)}
                      className="bg-forest text-white text-xs h-8 gap-1.5"
                    >
                      <Globe size={13} /> Ingest Official URL
                    </Button>
                    {src.source_url && (
                      <a
                        href={src.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 rounded-md border border-line px-3 h-8 text-xs font-semibold text-ink hover:bg-canvas"
                      >
                        Open URL <ExternalLink size={12} />
                      </a>
                    )}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>

          {documents.length > 0 && (
            <Card className="border-line">
              <CardContent className="p-5 space-y-2">
                <h3 className="text-sm font-extrabold text-ink">Ingested Source Documents ({documents.length})</h3>
                <div className="space-y-2 text-xs">
                  {documents.map((doc) => (
                    <div key={doc.id} className="flex items-center justify-between border-b border-line/60 pb-2">
                      <div>
                        <strong>{doc.document_title}</strong> ({doc.page_count} pp., OCR: {doc.ocr_pages_count}) · SHA256:{" "}
                        {doc.content_sha256.slice(0, 12)}...
                      </div>
                      <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => handleOpenPreview(doc.id)}>
                        Preview
                      </Button>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* ── TAB 3: CROP & GEOGRAPHY PHASE 4 READINESS ── */}
        <TabsContent value="readiness" className="space-y-5">
          {readiness && (
            <>
              <div className="grid gap-4 sm:grid-cols-3">
                <Card className="border-line">
                  <CardContent className="p-4">
                    <span className="text-[10px] font-bold uppercase text-muted">Canonical Crops</span>
                    <div className="text-2xl font-extrabold text-ink">{readiness.total_canonical_crops}</div>
                  </CardContent>
                </Card>
                <Card className="border-green-200 bg-[#f7fbf7]">
                  <CardContent className="p-4">
                    <span className="text-[10px] font-bold uppercase text-forest">Passing Phase 4 Gate</span>
                    <div className="text-2xl font-extrabold text-forest">{readiness.crops_passing_phase4_gate}</div>
                  </CardContent>
                </Card>
                <Card className="border-amber-200 bg-amber-50/40">
                  <CardContent className="p-4">
                    <span className="text-[10px] font-bold uppercase text-amber-900">Insufficient Evidence</span>
                    <div className="text-2xl font-extrabold text-amber-900">
                      {readiness.crops_with_insufficient_evidence}
                    </div>
                  </CardContent>
                </Card>
              </div>

              <Card className="border-line">
                <CardContent className="p-5 space-y-3">
                  <h3 className="text-sm font-extrabold text-ink">Priority Crop Cohort Status</h3>
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    {readiness.priority_cohort.map((item) => (
                      <div key={item.canonical_crop_code} className="rounded-xl border border-line p-3 space-y-1.5 text-xs">
                        <div className="flex items-center justify-between">
                          <strong className="text-ink">{item.english_name}</strong>
                          <Badge className={item.passes_phase4_gate ? "bg-leaf text-white border-0 text-[10px]" : "bg-amber-100 text-amber-900 border-0 text-[10px]"}>
                            {item.passes_phase4_gate ? "Phase 4 Ready" : "Insufficient"}
                          </Badge>
                        </div>
                        <p className="text-[11px] text-muted">
                          Approved: {item.approved_active_facts_count} · Pending: {item.pending_candidates_count} · Archived: {item.archived_or_stale_count}
                        </p>
                        {item.missing_dimensions.length > 0 && (
                          <p className="text-[10px] text-amber-800">Missing: {item.missing_dimensions.join(", ")}</p>
                        )}
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>

              {readiness.vidarbha_batch1_cohort && readiness.vidarbha_batch1_cohort.length > 0 && (
                <Card className="border-line">
                  <CardContent className="p-5 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-sm font-extrabold text-ink">
                        Vidarbha Batch 1 Crop Readiness (Cotton, Soybean, Pigeon Pea, Sorghum, Chickpea, Rice)
                      </h3>
                      <span className="text-[11px] text-muted">
                        Contingency candidates (isolated): {readiness.contingency_candidates_count ?? 0}
                      </span>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                      {readiness.vidarbha_batch1_cohort.map((item) => (
                        <div key={item.canonical_crop_code} className="rounded-xl border border-line p-3 space-y-1.5 text-xs">
                          <div className="flex items-center justify-between">
                            <strong className="text-ink">{item.english_name}</strong>
                            <Badge className={item.passes_phase4_gate ? "bg-leaf text-white border-0 text-[10px]" : "bg-amber-100 text-amber-900 border-0 text-[10px]"}>
                              {item.passes_phase4_gate ? "Phase 4 Ready" : "Insufficient"}
                            </Badge>
                          </div>
                          <p className="text-[11px] text-muted">
                            Approved: {item.approved_active_facts_count} · Pending: {item.pending_candidates_count} · Contingency: {item.contingency_candidates_count ?? 0}
                          </p>
                          {item.missing_dimensions.length > 0 && (
                            <p className="text-[10px] text-amber-800">Missing: {item.missing_dimensions.join(", ")}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              )}

              {readiness.source_readiness_matrix && readiness.source_readiness_matrix.length > 0 && (
                <Card className="border-line">
                  <CardContent className="p-5 space-y-3">
                    <h3 className="text-sm font-extrabold text-ink">
                      Source-Level Evidence Lifecycle Readiness (Accessibility vs. Legal Approval)
                    </h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-[11px] border-collapse">
                        <thead>
                          <tr className="border-b border-line text-muted">
                            <th className="py-2 pr-3">Source</th>
                            <th className="py-2 pr-2">Rights State</th>
                            <th className="py-2 pr-2">Accessible</th>
                            <th className="py-2 pr-2">Ingested</th>
                            <th className="py-2 pr-2">Extracted</th>
                            <th className="py-2 pr-2">Rights Verified</th>
                            <th className="py-2 pr-2">Reviewed</th>
                            <th className="py-2">Operational</th>
                          </tr>
                        </thead>
                        <tbody>
                          {readiness.source_readiness_matrix.map((row) => (
                            <tr key={row.source_key} className="border-b border-line/50">
                              <td className="py-2 pr-3 font-medium text-ink">
                                {row.source_name}
                                {row.rights_conflict_flag && (
                                  <span className="ml-1 text-[10px] text-amber-800">(Conflict)</span>
                                )}
                              </td>
                              <td className="py-2 pr-2">{row.rights_status}</td>
                              <td className="py-2 pr-2">{row.document_accessible ? "Yes" : "No"}</td>
                              <td className="py-2 pr-2">{row.document_ingested ? "Yes" : "No"}</td>
                              <td className="py-2 pr-2">{row.facts_extracted ? "Yes" : "No"}</td>
                              <td className="py-2 pr-2">{row.rights_verified ? "Yes" : "No"}</td>
                              <td className="py-2 pr-2">{row.facts_reviewed ? "Yes" : "No"}</td>
                              <td className="py-2 font-bold">
                                {row.operationally_approved ? "Approved" : "Blocked / Pending"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </CardContent>
                </Card>
              )}

              {readiness.licensing_blockers.length > 0 && (
                <Card className="border-amber-200 bg-amber-50/40">
                  <CardContent className="p-5 space-y-2">
                    <h3 className="text-sm font-extrabold text-amber-900 flex items-center gap-1.5">
                      <ShieldAlert size={16} /> Sources Blocked Pending Licence / Permission Verification
                    </h3>
                    <ul className="text-xs text-amber-900 space-y-1">
                      {readiness.licensing_blockers.map((b) => (
                        <li key={b.source_key}>
                          <strong>{b.source_name}</strong> ({b.licence_status}) — {b.source_url}
                        </li>
                      ))}
                    </ul>
                  </CardContent>
                </Card>
              )}
            </>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
