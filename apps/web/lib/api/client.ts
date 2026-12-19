import type {
  AgroClimaticZoneCatalogItem,
  AdminBoundarySearchResponse,
  CanonicalCropItem,
  CropKnowledgeCoverageReport,
  DataReadinessReport,
  FarmSpatialAnalysis,
  UnifiedCropProfile,
  GeoJSONGeometry,
  Farm,
  FarmCreate,
  FarmUpdate,
  CurrentWeather,
  WeatherForecast,
  ClimateSummary,
  SoilProfile,
  SoilTestReport,
  SoilReportMeasurement,
  FarmHealthSnapshot,
  WaterSource,
  WaterSourceCreatePayload,
  WaterReportDetail,
  WaterMeasurementInputPayload,
  WaterEvaluation,
  SatelliteObservation,
  SatelliteSyncResponse,
  CropDoctorStatus,
  CropDoctorPrediction,
  HeatRiskCropsResponse,
  CropHeatRequest,
  CropHeatResponse,
  WorkerHeatRequest,
  WorkerHeatResponse,
  FarmHeatRiskRequest,
  FarmHeatRiskResponse,
  Crop,
  CropRequirement,
  CropFullProfile,
  MaharashtraSeasonCalendar,
  GovernmentScheme,
  SchemeFilters,
  SchemeAdminStatus,
  IncomeOpportunity,
  CropDecisionResponse,
  FarmEvaluationRequest,
  FarmEvaluationResponse,
  AgriculturalExplanationResponse,
  RecommendationEvaluateRequest,
  RecommendationHistoryItem,
  RecommendationRunResponse,
  ActivationCandidate,
  ActivationReadinessReport,
  ActivationReviewPayload,
  DocumentPreviewResponse,
  IngestedSourceDocument,
  OfficialEvidenceSource,
  SourceRightsVerificationPayload,
  VidarbhaBatchRunResult,
} from "./types";

export const API_BASE_URL =
  typeof window !== "undefined"
    ? ""
    : process.env.INTERNAL_API_URL ||
      process.env.NEXT_PUBLIC_API_BASE_URL ||
      "http://127.0.0.1:8000";

export const DEFAULT_DEV_USER_ID = "00000000-0000-0000-0000-000000000001";

/**
 * Returns authentication headers based on active session token or development bypass.
 */
export function getAuthHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};

  if (typeof window !== "undefined") {
    // 1. Check for live Supabase JWT token in localStorage/cookie
    const token = localStorage.getItem("cropnet_access_token");
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
      return headers;
    }

    // 2. Dev mode bypass
    const devUserId = localStorage.getItem("cropnet_dev_user_id") || DEFAULT_DEV_USER_ID;
    headers["X-Dev-User-Id"] = devUserId;
  } else {
    // Server-side fallback for local development
    headers["X-Dev-User-Id"] = DEFAULT_DEV_USER_ID;
  }

  return headers;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const authHeaders = getAuthHeaders();
  const url = `${API_BASE_URL.replace(/\/$/, "")}${path}`;

  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "Accept": "application/json",
      ...authHeaders,
      ...init?.headers,
    },
  });

  if (!response.ok) {
    let errorDetail = `API request failed with status ${response.status}`;
    try {
      const errJson = await response.json();
      if (errJson && errJson.detail) {
        if (typeof errJson.detail === "string") {
          errorDetail = errJson.detail;
        } else if (Array.isArray(errJson.detail)) {
          errorDetail = errJson.detail.map((d: any) => d.msg || JSON.stringify(d)).join("; ");
        }
      }
    } catch {
      // Ignore JSON parsing failure for non-JSON errors
    }
    const err = new Error(errorDetail) as Error & { status: number };
    err.status = response.status;
    throw err;
  }

  // Handle 204 No Content
  if (response.status === 204) {
    return {} as T;
  }

  return response.json() as Promise<T>;
}

export async function apiUpload<T>(path: string, formData: FormData): Promise<T> {
  const authHeaders = getAuthHeaders();
  // Do NOT set Content-Type header so browser sets multipart boundary automatically
  delete (authHeaders as any)["Content-Type"];

  const url = `${API_BASE_URL.replace(/\/$/, "")}${path}`;

  const response = await fetch(url, {
    method: "POST",
    headers: {
      ...authHeaders,
    },
    body: formData,
  });

  if (!response.ok) {
    let errorDetail = `Upload failed with status ${response.status}`;
    try {
      const errJson = await response.json();
      if (errJson && errJson.detail) {
        errorDetail = typeof errJson.detail === "string" ? errJson.detail : JSON.stringify(errJson.detail);
      }
    } catch {
      // fallback
    }
    const err = new Error(errorDetail) as Error & { status: number };
    err.status = response.status;
    throw err;
  }

  return response.json() as Promise<T>;
}

// ── Specific API Client Modules ──────────────────────────────────────────────

export const farmsApi = {
  list: () => apiFetch<Farm[]>("/api/v1/farms"),
  get: (id: string) => apiFetch<Farm>(`/api/v1/farms/${id}`),
  create: (data: FarmCreate) =>
    apiFetch<Farm>("/api/v1/farms", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  update: (id: string, data: FarmUpdate) =>
    apiFetch<Farm>(`/api/v1/farms/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  delete: (id: string) =>
    apiFetch<void>(`/api/v1/farms/${id}`, {
      method: "DELETE",
    }),
};

export const weatherApi = {
  getCurrent: (farmId: string) => apiFetch<CurrentWeather>(`/api/v1/farms/${farmId}/weather/current`),
  getForecast: (farmId: string) => apiFetch<WeatherForecast>(`/api/v1/farms/${farmId}/weather/forecast`),
  getClimateSummary: (farmId: string) => apiFetch<ClimateSummary>(`/api/v1/farms/${farmId}/weather/climate-summary`),
};

export const soilApi = {
  getProfile: (farmId: string) => apiFetch<SoilProfile>(`/api/v1/farms/${farmId}/soil`),
  analyse: (farmId: string, depth = "0-5cm", forceRefresh = false) =>
    apiFetch<SoilProfile>(`/api/v1/farms/${farmId}/soil/analyse`, {
      method: "POST",
      body: JSON.stringify({ depth, force_refresh: forceRefresh }),
    }),
  listReports: (farmId: string) => apiFetch<SoilTestReport[]>(`/api/v1/farms/${farmId}/soil-reports`),
  getReport: (farmId: string, reportId: string) =>
    apiFetch<SoilTestReport>(`/api/v1/farms/${farmId}/soil-reports/${reportId}`),
  uploadReport: (farmId: string, file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiUpload<SoilTestReport>(`/api/v1/farms/${farmId}/soil-reports/upload`, formData);
  },
  correctMeasurement: (
    farmId: string,
    reportId: string,
    measurementId: string,
    data: { corrected_value: number; corrected_unit?: string; farmer_notes?: string }
  ) =>
    apiFetch<SoilReportMeasurement>(
      `/api/v1/farms/${farmId}/soil-reports/${reportId}/measurements/${measurementId}`,
      {
        method: "PATCH",
        body: JSON.stringify(data),
      }
    ),
  reprocessReport: (farmId: string, reportId: string) =>
    apiFetch<SoilTestReport>(`/api/v1/farms/${farmId}/soil-reports/${reportId}/reprocess`, {
      method: "POST",
    }),
  confirmReport: (farmId: string, reportId: string, confirmedData?: any) =>
    apiFetch<SoilTestReport>(`/api/v1/farms/${farmId}/soil-reports/${reportId}/confirm`, {
      method: "POST",
      body: JSON.stringify(confirmedData || {}),
    }),
  deleteReport: (farmId: string, reportId: string) =>
    apiFetch<void>(`/api/v1/farms/${farmId}/soil-reports/${reportId}`, {
      method: "DELETE",
    }),
  getDocumentUrl: (farmId: string, reportId: string) =>
    `${API_BASE_URL.replace(/\/$/, "")}/api/v1/farms/${farmId}/soil-reports/${reportId}/document`,
};

export const farmHealthApi = {
  getSnapshot: (farmId: string, forceRefresh = false, targetSeason?: string) => {
    const params = new URLSearchParams();
    if (forceRefresh) params.set("force_refresh", "true");
    if (targetSeason) params.set("target_season", targetSeason);
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<FarmHealthSnapshot>(`/api/v1/farms/${farmId}/health-snapshot${qs}`);
  },
  invalidate: (farmId: string) =>
    apiFetch<{ message: string }>(`/api/v1/farms/${farmId}/health-snapshot/invalidate`, {
      method: "POST",
    }),
};

export const waterApi = {
  listSources: (farmId: string) => apiFetch<WaterSource[]>(`/api/v1/farms/${farmId}/water/sources`),
  createSource: (farmId: string, data: WaterSourceCreatePayload) =>
    apiFetch<WaterSource>(`/api/v1/farms/${farmId}/water/sources`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  uploadReport: (farmId: string, file: File, waterSourceId?: string, laboratoryName?: string) => {
    const formData = new FormData();
    formData.append("file", file);
    if (waterSourceId) formData.append("water_source_id", waterSourceId);
    if (laboratoryName) formData.append("laboratory_name", laboratoryName);
    return apiUpload<WaterReportDetail>(`/api/v1/farms/${farmId}/water/reports/upload`, formData);
  },
  addManualMeasurements: (
    farmId: string,
    reportId: string,
    measurements: WaterMeasurementInputPayload[]
  ) =>
    apiFetch<WaterReportDetail>(`/api/v1/farms/${farmId}/water/reports/${reportId}/measurements`, {
      method: "POST",
      body: JSON.stringify({ measurements }),
    }),
  confirmReport: (
    farmId: string,
    reportId: string,
    payload?: {
      corrections?: Array<{ measurement_id: string; farmer_corrected_value: number; farmer_notes?: string }>;
      manual_measurements?: WaterMeasurementInputPayload[];
      laboratory_name?: string;
    }
  ) =>
    apiFetch<any>(`/api/v1/farms/${farmId}/water/reports/${reportId}/confirm`, {
      method: "POST",
      body: JSON.stringify(payload || { corrections: [], manual_measurements: [] }),
    }),
  getEvaluation: (farmId: string, waterSourceId?: string) => {
    const qs = waterSourceId ? `?water_source_id=${encodeURIComponent(waterSourceId)}` : "";
    return apiFetch<WaterEvaluation>(`/api/v1/farms/${farmId}/water/evaluation${qs}`);
  },
};

export const satelliteApi = {
  sync: (farmId: string) =>
    apiFetch<SatelliteSyncResponse>(`/api/v1/farms/${farmId}/satellite/sync`, {
      method: "POST",
    }),
  getLatest: (farmId: string) => apiFetch<SatelliteObservation>(`/api/v1/farms/${farmId}/satellite/latest`),
  getTimeseries: (farmId: string) => apiFetch<any>(`/api/v1/farms/${farmId}/satellite/timeseries`),
};

export const cropsApi = {
  list: (category?: string, season?: string) => {
    const params = new URLSearchParams();
    if (category) params.set("category", category);
    if (season) params.set("season", season);
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<Crop[]>(`/api/v1/crops${qs}`);
  },
  get: (id: string) => apiFetch<CropFullProfile>(`/api/v1/crops/${id}`),
  getRequirements: (id: string) => apiFetch<CropRequirement>(`/api/v1/crops/${id}/requirements`),
  seasons: () => apiFetch<MaharashtraSeasonCalendar[]>("/api/v1/agriculture/seasons"),
};

export const cropDoctorApi = {
  getStatus: () => apiFetch<CropDoctorStatus>("/api/v1/crop-doctor/status"),
  getDiseases: () =>
    apiFetch<{ total_diseases: number; diseases: import("./types").CropDoctorDiseaseItem[] }>(
      "/api/v1/crop-doctor/diseases"
    ),
  predict: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiUpload<CropDoctorPrediction>("/api/v1/crop-doctor/predict", formData);
  },
  diagnoseSymptoms: (payload: { crop: string; symptoms?: string; disease_key?: string }) =>
    apiFetch<CropDoctorPrediction>("/api/v1/crop-doctor/diagnose-symptoms", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

export const heatRiskApi = {
  getCrops: () => apiFetch<HeatRiskCropsResponse>("/api/v1/heat-risk/crops"),
  assessCrop: (data: CropHeatRequest) =>
    apiFetch<CropHeatResponse>("/api/v1/heat-risk/crop", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  assessWorker: (data: WorkerHeatRequest) =>
    apiFetch<WorkerHeatResponse>("/api/v1/heat-risk/worker", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  assessFarm: (farmId: string, data?: Partial<FarmHeatRiskRequest>) =>
    apiFetch<FarmHeatRiskResponse>(`/api/v1/heat-risk/farm/${farmId}`, {
      method: "POST",
      body: JSON.stringify(data || { crop_code: "soybean" }),
    }),
};

export const schemesApi = {
  list: (params?: { search?: string; category?: string; government_level?: string; state?: string }) => {
    const q = new URLSearchParams();
    if (params?.search) q.set("search", params.search);
    if (params?.category) q.set("category", params.category);
    if (params?.government_level) q.set("government_level", params.government_level);
    if (params?.state) q.set("state", params.state);
    const qs = q.toString() ? `?${q.toString()}` : "";
    return apiFetch<GovernmentScheme[]>(`/api/v1/schemes${qs}`);
  },
  getFilters: () => apiFetch<SchemeFilters>("/api/v1/schemes/filters"),
  get: (id: string) => apiFetch<GovernmentScheme>(`/api/v1/schemes/${id}`),
  getAdminStatus: () => apiFetch<SchemeAdminStatus>("/api/v1/schemes/admin/status"),
  create: (data: Partial<GovernmentScheme>) =>
    apiFetch<GovernmentScheme>("/api/v1/schemes", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  update: (id: string, data: Partial<GovernmentScheme>) =>
    apiFetch<GovernmentScheme>(`/api/v1/schemes/${id}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  delete: (id: string) =>
    apiFetch<void>(`/api/v1/schemes/${id}`, {
      method: "DELETE",
    }),
  seed: () =>
    apiFetch<{ message: string; count: number }>("/api/v1/schemes/seed", {
      method: "POST",
    }),
};

export const incomeApi = {
  listOpportunities: (category?: string, maxBudget?: number) => {
    const params = new URLSearchParams();
    if (category) params.set("category", category);
    if (maxBudget) params.set("max_budget", maxBudget.toString());
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<IncomeOpportunity[]>(`/api/v1/income/opportunities${qs}`);
  },
  getOpportunity: (id: string) => apiFetch<IncomeOpportunity>(`/api/v1/income/opportunities/${id}`),
};

export const advisoryApi = {
  evaluateFarm: (data: FarmEvaluationRequest) =>
    apiFetch<FarmEvaluationResponse>("/api/v1/agriculture/evaluate-farm", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  getDecision: (decisionId: string) =>
    apiFetch<FarmEvaluationResponse>(`/api/v1/agriculture/decision/${decisionId}`),
  processFollowup: (data: { decision_id: string; answers: Record<string, any> }) =>
    apiFetch<FarmEvaluationResponse>("/api/v1/agriculture/follow-up", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  explainDecision: (data: { decision_id: string; language?: string }) =>
    apiFetch<AgriculturalExplanationResponse>(
      "/api/v1/agriculture/explain-decision",
      {
        method: "POST",
        body: JSON.stringify(data),
      }
    ),
  conversation: (data: {
    decision_id: string;
    message: string;
    language?: string;
    history?: Array<{ role: string; content: string; timestamp?: string }>;
    submitted_answers?: Record<string, any>;
  }) =>
    apiFetch<AgriculturalExplanationResponse>("/api/v1/agriculture/conversation", {
      method: "POST",
      body: JSON.stringify(data),
    }),
};

export const spatialApi = {
  getZoneCatalog: () =>
    apiFetch<{
      zones: AgroClimaticZoneCatalogItem[];
      verified_polygon_coverage_loaded: boolean;
      note?: string | null;
    }>("/api/v1/spatial/agro-climatic-zones/catalog"),
  getFarmAnalysis: (farmId: string, includeLiveRaster = false) =>
    apiFetch<FarmSpatialAnalysis>(
      `/api/v1/spatial/farms/${farmId}?include_live_raster=${includeLiveRaster ? "true" : "false"}`
    ),
  analyzeGeometry: (geometry: GeoJSONGeometry, includeLiveRaster = false) =>
    apiFetch<FarmSpatialAnalysis>("/api/v1/spatial/analyze", {
      method: "POST",
      body: JSON.stringify({ geometry, include_live_raster: includeLiveRaster }),
    }),
  searchBoundaries: (query: string, adminLevel?: string) => {
    const params = new URLSearchParams();
    params.set("q", query);
    if (adminLevel) params.set("admin_level", adminLevel);
    return apiFetch<AdminBoundarySearchResponse>(`/api/v1/spatial/boundaries/search?${params.toString()}`);
  },
};

export const dataFoundationApi = {
  getReadiness: () => apiFetch<DataReadinessReport>("/api/v1/data-foundation/readiness"),
  listSources: () => apiFetch<DataReadinessReport["sources"]>("/api/v1/data-foundation/sources"),
  ingestCanonicalApy: (versionLabel = "1997-2019-canonical") =>
    apiFetch<Record<string, any>>(
      `/api/v1/data-foundation/apy/ingest-canonical?version_label=${encodeURIComponent(versionLabel)}`,
      { method: "POST" }
    ),
  reviewEvidence: (
    candidateId: string,
    payload: {
      target_status: "approved" | "rejected" | "pending_review" | "superseded";
      comment?: string;
      reviewed_zone_code?: string;
      reviewed_canonical_crop_code?: string;
    }
  ) =>
    apiFetch<Record<string, any>>(`/api/v1/data-foundation/evidence/${candidateId}/review`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

export const cropKnowledgeApi = {
  listCatalogue: (category?: string, cycleType?: string) => {
    const params = new URLSearchParams();
    if (category) params.set("category", category);
    if (cycleType) params.set("cycle_type", cycleType);
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<CanonicalCropItem[]>(`/api/v1/crop-knowledge/catalogue${qs}`);
  },
  getProfile: (cropRef: string, opts?: { zone_code?: string; district_name?: string; season_code?: string }) => {
    const params = new URLSearchParams();
    if (opts?.zone_code) params.set("zone_code", opts.zone_code);
    if (opts?.district_name) params.set("district_name", opts.district_name);
    if (opts?.season_code) params.set("season_code", opts.season_code);
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<UnifiedCropProfile>(`/api/v1/crop-knowledge/crops/${encodeURIComponent(cropRef)}${qs}`);
  },
  getCoverage: (opts?: { category?: string; zone_code?: string; season_code?: string }) => {
    const params = new URLSearchParams();
    if (opts?.category) params.set("category", opts.category);
    if (opts?.zone_code) params.set("zone_code", opts.zone_code);
    if (opts?.season_code) params.set("season_code", opts.season_code);
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<CropKnowledgeCoverageReport>(`/api/v1/crop-knowledge/coverage${qs}`);
  },
};

export const recommendationsApi = {
  evaluate: (payload: RecommendationEvaluateRequest) =>
    apiFetch<RecommendationRunResponse>("/api/v1/recommendations/evaluate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  evaluateFarm: (farmId: string, payload?: RecommendationEvaluateRequest) =>
    apiFetch<RecommendationRunResponse>(`/api/v1/recommendations/farms/${farmId}/evaluate`, {
      method: "POST",
      body: JSON.stringify(payload || { farm_id: farmId }),
    }),
  getRun: (runId: string) =>
    apiFetch<RecommendationRunResponse>(`/api/v1/recommendations/runs/${runId}`),
  replayRun: (runId: string) =>
    apiFetch<{ run_id: string; deterministic_match: boolean }>(
      `/api/v1/recommendations/runs/${runId}/replay`
    ),
  getFarmHistory: (farmId: string, limit = 20) =>
    apiFetch<RecommendationHistoryItem[]>(
      `/api/v1/recommendations/farms/${farmId}/history?limit=${limit}`
    ),
  getFarmCoverage: (farmId: string, seasonCode?: string) => {
    const qs = seasonCode ? `?season_code=${encodeURIComponent(seasonCode)}` : "";
    return apiFetch<Record<string, any>>(`/api/v1/recommendations/farms/${farmId}/coverage${qs}`);
  },
};

export const evidenceActivationApi = {
  listSources: () => apiFetch<OfficialEvidenceSource[]>("/api/v1/evidence-activation/sources"),
  seedOfficialSources: () =>
    apiFetch<{ created: number }>("/api/v1/evidence-activation/sources/seed-official", {
      method: "POST",
    }),
  updateSourceLicence: (
    sourceKey: string,
    payload: { licence_status: string; permitted_usage?: string; reason: string }
  ) =>
    apiFetch<Record<string, any>>(
      `/api/v1/evidence-activation/sources/${encodeURIComponent(sourceKey)}/licence`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  ingestSourceUrl: (
    sourceKey: string,
    payload?: { version_label?: string; publication_date?: string; edition?: string }
  ) =>
    apiFetch<Record<string, any>>(
      `/api/v1/evidence-activation/sources/${encodeURIComponent(sourceKey)}/ingest-url`,
      {
        method: "POST",
        body: JSON.stringify(payload || {}),
      }
    ),
  uploadPublication: (sourceKey: string, formData: FormData) =>
    apiUpload<Record<string, any>>(
      `/api/v1/evidence-activation/sources/${encodeURIComponent(sourceKey)}/upload`,
      formData
    ),
  listDocuments: (sourceKey?: string) => {
    const qs = sourceKey ? `?source_key=${encodeURIComponent(sourceKey)}` : "";
    return apiFetch<IngestedSourceDocument[]>(`/api/v1/evidence-activation/documents${qs}`);
  },
  previewDocument: (documentId: string, pageNumber?: number) => {
    const qs = pageNumber != null ? `?page_number=${pageNumber}` : "";
    return apiFetch<DocumentPreviewResponse>(
      `/api/v1/evidence-activation/documents/${encodeURIComponent(documentId)}/preview${qs}`
    );
  },
  listCandidates: (filters?: {
    crop?: string;
    institution?: string;
    source_key?: string;
    district?: string;
    zone_code?: string;
    season?: string;
    review_status?: string;
    evidence_category?: string;
    language_code?: string;
  }) => {
    const params = new URLSearchParams();
    if (filters?.crop) params.set("crop", filters.crop);
    if (filters?.institution) params.set("institution", filters.institution);
    if (filters?.source_key) params.set("source_key", filters.source_key);
    if (filters?.district) params.set("district", filters.district);
    if (filters?.zone_code) params.set("zone_code", filters.zone_code);
    if (filters?.season) params.set("season", filters.season);
    if (filters?.review_status) params.set("review_status", filters.review_status);
    if (filters?.evidence_category) params.set("evidence_category", filters.evidence_category);
    if (filters?.language_code) params.set("language_code", filters.language_code);
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<ActivationCandidate[]>(`/api/v1/evidence-activation/candidates${qs}`);
  },
  reviewCandidate: (candidateId: string, payload: ActivationReviewPayload) =>
    apiFetch<Record<string, any>>(
      `/api/v1/evidence-activation/candidates/${encodeURIComponent(candidateId)}/review`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  getReadiness: (opts?: { zone_code?: string; district?: string; target_year?: number }) => {
    const params = new URLSearchParams();
    if (opts?.zone_code) params.set("zone_code", opts.zone_code);
    if (opts?.district) params.set("district", opts.district);
    if (opts?.target_year != null) params.set("target_year", String(opts.target_year));
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiFetch<ActivationReadinessReport>(`/api/v1/evidence-activation/readiness${qs}`);
  },
  runVidarbhaBatch: (payload?: { source_keys?: string[]; resume_failed_only?: boolean }) =>
    apiFetch<VidarbhaBatchRunResult>("/api/v1/evidence-activation/vidarbha-batch/run", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    }),
  verifySourceRights: (sourceKey: string, payload: SourceRightsVerificationPayload) =>
    apiFetch<Record<string, any>>(
      `/api/v1/evidence-activation/sources/${encodeURIComponent(sourceKey)}/rights`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
  uploadPermissionEvidence: (sourceKey: string, formData: FormData) =>
    apiUpload<Record<string, any>>(
      `/api/v1/evidence-activation/sources/${encodeURIComponent(sourceKey)}/permission-evidence/upload`,
      formData
    ),
  getRightsAuditTrail: (sourceKey?: string) => {
    const qs = sourceKey ? `?source_key=${encodeURIComponent(sourceKey)}` : "";
    return apiFetch<Array<Record<string, any>>>(`/api/v1/evidence-activation/sources/rights-audit${qs}`);
  },
};
