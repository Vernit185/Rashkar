/**
 * CropNet AI — Authoritative TypeScript types mirroring FastAPI backend schemas.
 * No fabricated values; optional and null fields are preserved.
 */

// ── Common & Geospatial ───────────────────────────────────────────────────────

export interface GeoJSONPoint {
  type: "Point";
  coordinates: [number, number];
}

export interface GeoJSONPolygon {
  type: "Polygon";
  coordinates: [number, number][][];
}

export interface GeoJSONMultiPolygon {
  type: "MultiPolygon";
  coordinates: [number, number][][][];
}

export type GeoJSONGeometry = GeoJSONPoint | GeoJSONPolygon | GeoJSONMultiPolygon;

export interface AgroClimaticZoneCatalogItem {
  code: string;
  name: string;
  label: string;
  loaded_in_db: boolean;
}

export interface AgroClimaticZoneIntersection {
  zone_code: string;
  zone_name: string;
  zone_label: string;
  area_hectares: number;
  area_acres: number;
  percentage_of_farm_mapped_area?: number | null;
  containment_status: string;
  source_provenance: string;
  dataset_version: string;
  licence: string;
}

export interface AgroClimaticZoneAnalysis {
  coverage_status: string;
  is_authoritative_postgis: boolean;
  spatial_query_engine: string;
  is_multi_zone: boolean;
  boundary_ambiguous: boolean;
  total_farm_area_hectares: number;
  mapped_area_hectares: number;
  unmapped_area_hectares: number;
  mapped_coverage_percent: number;
  intersections: AgroClimaticZoneIntersection[];
  overall_summary: string;
}

export interface AdministrativeLookupResult {
  coverage_status: string;
  is_authoritative_postgis: boolean;
  spatial_query_engine: string;
  resolved_hierarchy: Record<string, string | null>;
  level_statuses: Record<string, string>;
  boundary_ambiguous: boolean;
  candidates: Array<{
    admin_level: string;
    state?: string | null;
    district?: string | null;
    taluka?: string | null;
    village?: string | null;
    lgd_code?: string | null;
    source_provenance: string;
    dataset_version: string;
    licence: string;
  }>;
  note?: string | null;
}

export interface FarmSpatialAnalysis {
  farm_id?: string | null;
  geometry_type: "Point" | "Polygon" | "MultiPolygon";
  srid: number;
  calculated_area_hectares: number;
  calculated_area_acres: number;
  declared_area_hectares?: number | null;
  declared_area_acres?: number | null;
  area_provenance: string;
  centroid: { longitude: number; latitude: number };
  representative_point: { longitude: number; latitude: number };
  within_maharashtra_bounds: boolean;
  administrative_lookup: AdministrativeLookupResult;
  agro_climatic_zones: AgroClimaticZoneAnalysis;
  soil_coverage: Record<string, any>;
  provenance: Record<string, any>;
}

export interface AdminBoundarySearchResponse {
  has_verified_coverage: boolean;
  results: Array<{
    id: string;
    admin_level: string;
    state?: string | null;
    district?: string | null;
    taluka?: string | null;
    village?: string | null;
    lgd_code?: string | null;
    centroid: { longitude: number; latitude: number };
    source_provenance: string;
    dataset_version: string;
    licence: string;
  }>;
  message?: string | null;
}

export interface DataReadinessSubject {
  subject: string;
  status: "ready" | "partial" | "stale" | "pending_review" | "missing" | "access_pending" | string;
  geography_coverage: string;
  statewide_coverage: boolean;
  licence_status: string;
  record_count?: number;
  stale?: boolean;
  freshness_note?: string | null;
  pending_review_count?: number;
  approved_count?: number;
}

export interface DataReadinessReport {
  generated_at: string;
  subjects: DataReadinessSubject[];
  sources: Array<{
    source_key: string;
    source_name: string;
    publisher: string;
    source_category: string;
    geographic_coverage: string;
    licence_name: string;
    licence_status: string;
    access_status: string;
    redistribution_allowed: boolean;
    versions_count: number;
    latest_version?: string | null;
    latest_status?: string | null;
  }>;
  validation_summary: {
    error_count: number;
    warning_count: number;
  };
}

export interface CanonicalCropItem {
  canonical_code: string;
  english_name: string;
  scientific_name: string;
  marathi_name: string;
  hindi_name: string;
  category: string;
  cycle_type: "annual_seasonal" | "perennial_horticultural" | string;
  crop_catalog_id?: string | null;
  legacy_ids: string[];
}

export interface UnifiedCropProfile {
  canonical_crop_code: string;
  english_name: string;
  scientific_name: string;
  marathi_name: string;
  hindi_name: string;
  category: string;
  cycle_type: string;
  legacy_ids: string[];
  knowledge_status: "approved_evidence_available" | "regional_only_not_statewide" | "insufficient_evidence" | string;
  operational_facts: Array<Record<string, any>>;
  regional_specific_facts: Array<Record<string, any>>;
  stale_records: Array<Record<string, any>>;
  approved_varieties: Array<Record<string, any>>;
  approved_cycles: Array<Record<string, any>>;
  approved_rotations_intercropping: Array<Record<string, any>>;
  governance_summary: {
    pending_review_facts: number;
    unresolved_conflicts: number;
    stale_approved_facts: number;
  };
}

export interface CropKnowledgeCoverageReport {
  total_canonical_crops: number;
  crops_with_approved_agronomic_evidence: number;
  crops_identity_only_insufficient_evidence: number;
  filters: Record<string, any>;
  crops: Array<{
    canonical_crop_code: string;
    english_name: string;
    category: string;
    cycle_type: string;
    overall_status: string;
    unresolved_conflicts_count: number;
    dimensions: Record<string, string>;
  }>;
}

// ── Farms ────────────────────────────────────────────────────────────────────

export interface Farm {
  id: string;
  name: string;
  taluka?: string | null;
  district?: string | null;
  state?: string;
  village?: string | null;
  geometry_type?: "Point" | "Polygon" | "MultiPolygon";
  geometry?: GeoJSONGeometry;
  irrigation_type?: string;
  water_source?: string;
  calculated_area_hectares?: number;
  calculated_area_acres?: number;
  declared_area_hectares?: number | null;
  declared_area_acres?: number | null;
  effective_area_hectares?: number | null;
  effective_area_acres?: number | null;
  area_provenance?: string;
  centroid_latitude?: number;
  centroid_longitude?: number;
  latitude?: number;
  longitude?: number;
  spatial_context?: FarmSpatialAnalysis | null;
  owner_id?: string;
  created_at?: string;
  updated_at?: string;
}

export interface FarmCreate {
  name: string;
  taluka?: string | null;
  village?: string | null;
  district?: string | null;
  state?: string;
  geometry: GeoJSONGeometry;
  declared_area_hectares?: number | null;
  declared_area_acres?: number | null;
  irrigation_type?: string;
  water_source?: string;
}

export interface FarmUpdate {
  name?: string;
  village?: string | null;
  taluka?: string | null;
  district?: string | null;
  state?: string;
  irrigation_type?: string;
  water_source?: string;
  geometry?: GeoJSONGeometry;
  declared_area_hectares?: number | null;
  declared_area_acres?: number | null;
}

// ── Weather & Climate ────────────────────────────────────────────────────────

export interface CurrentWeather {
  farm_id?: string;
  source: string;
  data_type?: string;
  observation_time: string;
  retrieval_time?: string;
  temperature_c: number;
  feels_like_c?: number;
  temperature_min_c?: number;
  temperature_max_c?: number;
  humidity_percent: number;
  wind_speed_ms?: number;
  wind_direction_deg?: number;
  precipitation_mm?: number;
  weather_condition: string;
  weather_description: string;
  weather_icon?: string;
  is_cached?: boolean;
}

export interface DailyForecastSummary {
  date: string;
  day_name: string;
  temp_min_c: number;
  temp_max_c: number;
  humidity_percent: number;
  weather_condition: string;
  weather_description: string;
  weather_icon: string;
  total_rain_mm: number;
  max_pop_pct: number;
}

export interface WeatherForecastPoint {
  forecast_time: string;
  timestamp?: string;
  temperature_c: number;
  temp_min_c?: number;
  temp_max_c?: number;
  humidity_percent: number;
  wind_speed_ms?: number;
  precipitation_probability_pct?: number;
  precipitation_mm: number;
  weather_condition: string;
  weather_description: string;
  weather_icon?: string;
}

export interface WeatherForecast {
  farm_id: string;
  source: string;
  data_type?: string;
  retrieval_time?: string;
  forecast_period?: string;
  daily_summaries?: DailyForecastSummary[];
  hourly_points?: WeatherForecastPoint[];
  forecasts?: WeatherForecastPoint[]; // legacy compatibility
  forecast_days_count?: number;
  is_cached?: boolean;
}

export interface ClimateSummary {
  farm_id: string;
  source: string;
  annual_rainfall_mm?: number;
  monsoon_rainfall_mm?: number;
  mean_temperature_c?: number;
  potential_water_stress_indicator?: string;
  notes?: string[];
}

// ── Soil Intelligence ────────────────────────────────────────────────────────

export interface SoilParameterObservation {
  parameter_key?: string;
  display_name?: string;
  value: number | null;
  unit?: string;
  source?: string;
  dataset_version?: string;
  depth_interval?: string;
  spatial_resolution?: string;
  vintage_year?: number | null;
  uncertainty?: number | null;
  verification_status?: string;
  availability_status?: string;
  farm_coverage_percent?: number;
  scientific_note?: string | null;
}

export interface SoilParameter {
  parameter_name: string;
  value: number | null;
  unit: string;
  depth?: string;
  source: string;
  verification_status: "VERIFIED" | "SPATIAL_ESTIMATE" | "NOT_VERIFIED";
}

export interface SoilProfile {
  profile_id?: string;
  farm_id: string;
  source?: string;
  source_dataset?: string;
  dataset_version?: string;
  spatial_resolution?: string;
  depth?: string;
  depth_interval?: string;
  taluka?: string | null;
  district?: string;
  state?: string;
  is_map_derived?: boolean;
  disclaimer?: string;
  soil_texture_class?: string | null;
  texture_class?: string | null;

  ph?: SoilParameterObservation | number | null;
  organic_carbon?: SoilParameterObservation | number | null;
  organic_carbon_percentage?: SoilParameterObservation | number | null;
  sand_percent?: SoilParameterObservation | number | null;
  sand_percentage?: SoilParameterObservation | number | null;
  silt_percent?: SoilParameterObservation | number | null;
  silt_percentage?: SoilParameterObservation | number | null;
  clay_percent?: SoilParameterObservation | number | null;
  clay_percentage?: SoilParameterObservation | number | null;
  total_nitrogen?: SoilParameterObservation | number | null;
  cation_exchange_capacity?: SoilParameterObservation | number | null;
  electrical_conductivity?: SoilParameterObservation | number | null;
  available_nitrogen?: SoilParameterObservation | number | null;
  available_phosphorus?: SoilParameterObservation | number | null;
  available_potassium?: SoilParameterObservation | number | null;
  nitrogen_available_kg_ha?: SoilParameterObservation | number | null;
  phosphorus_available_kg_ha?: SoilParameterObservation | number | null;
  potassium_available_kg_ha?: SoilParameterObservation | number | null;

  mapped_soil_zones?: any[];
  additional_parameters?: Record<string, SoilParameterObservation>;
  parameters?: Record<string, SoilParameter>;
  available_parameters_count?: number;
  total_requested_parameters?: number;
  data_completeness_ratio?: number;
  last_analyzed?: string;
  created_at?: string;
}

export interface SoilReportMeasurement {
  id: string;
  report_id?: string;
  farm_id?: string;
  parameter_key?: string;
  parameter_category?: string;
  original_parameter_name?: string;
  display_name?: string;
  parameter_name?: string;
  parameter_code?: string;
  original_value?: number | null;
  original_value_text?: string | null;
  original_unit?: string;
  normalized_value?: number | null;
  normalized_unit?: string | null;
  numeric_value?: number | null;
  unit?: string;
  analytical_method?: string | null;
  lab_reference_range?: Record<string, any> | null;
  lab_rating?: string | null;
  page_number?: number;
  sample_id?: string | null;
  sample_designation?: string | null;
  area_type?: string | null;
  extraction_confidence?: number;
  confidence_score?: number;
  is_ambiguous?: boolean;
  verification_status?: string;
  verified?: boolean;
  farmer_corrected_value?: number | null;
  farmer_notes?: string | null;
  interpretation?: string;
  created_at?: string;
  updated_at?: string;
}

export interface SoilTestReport {
  id: string;
  farm_id: string;
  user_id?: string;
  original_filename?: string;
  file_name?: string;
  upload_timestamp: string;
  laboratory_name?: string | null;
  lab_number?: string | null;
  report_date?: string | null;
  sample_collection_date?: string | null;
  sample_date?: string | null;
  date_received?: string | null;
  date_processed?: string | null;
  sample_depth_interval?: string | null;
  depth_provenance?: string;
  sampling_point_name?: string | null;
  extraction_status?: "UPLOADED" | "PROCESSING" | "NEEDS_REVIEW" | "CONFIRMED" | "FAILED" | string;
  review_status?: "NEEDS_REVIEW" | "PARTIALLY_REVIEWED" | "CONFIRMED" | "REJECTED" | string;
  status?: "PROCESSING" | "NEEDS_REVIEW" | "CONFIRMED" | "REJECTED" | "FAILED" | string;
  total_measurements?: number;
  confirmed_measurements?: number;
  storage_path?: string;
  file_size_bytes?: number;
  mime_type?: string;
  extraction_error?: string | null;
  reviewed_at?: string | null;
  confirmed_at?: string | null;
  signed_document_url?: string | null;
  measurements?: SoilReportMeasurement[];
  created_at?: string;
  updated_at?: string;
}

// ── Farm Health Snapshot ─────────────────────────────────────────────────────

export interface HealthDomainState {
  availability_state: "AVAILABLE" | "PARTIALLY_AVAILABLE" | "NOT_AVAILABLE" | "STALE" | "INSUFFICIENT_EVIDENCE";
  last_updated?: string | null;
  data_age_days?: number | null;
  provenance?: string | null;
  [key: string]: any;
}

export interface FarmHealthSnapshot {
  contract_version: string;
  farm_id: string;
  farm_name: string;
  owner_id?: string;
  taluka: string;
  district?: string;
  state?: string;
  calculated_area_hectares?: number;
  calculated_area_acres?: number;
  snapshot_timestamp: string;
  overall_evidence_overview: {
    domains_available: number;
    domains_partially_available: number;
    domains_stale: number;
    domains_not_available: number;
    domains_insufficient_evidence: number;
    total_domains: number;
    actionable_summary: string;
  };
  soil: HealthDomainState;
  water: HealthDomainState;
  satellite: HealthDomainState;
  weather: HealthDomainState;
  crop_context: HealthDomainState;
  governance_notice: string;
}

// ── Water Intelligence ───────────────────────────────────────────────────────

export type WaterSourceType =
  | "borewell"
  | "open_well"
  | "canal"
  | "river"
  | "reservoir"
  | "farm_pond"
  | "rainwater_harvesting"
  | "other";

export type SeasonalAvailability =
  | "perennial"
  | "seasonal_monsoon"
  | "seasonal_winter"
  | "summer_dry"
  | "kharif_only"
  | "rabi_only";

export interface WaterSource {
  id: string;
  farm_id: string;
  name: string;
  source_type: WaterSourceType;
  location_description?: string | null;
  seasonal_availability: SeasonalAvailability | string;
  reliability: "reliable" | "moderate" | "intermittent" | "unreliable" | string;
  daily_available_hours?: number | null;
  irrigation_method: "drip" | "sprinkler" | "furrow" | "flood" | "basin" | "other" | string;
  measured_capacity_lph?: number | null;
  capacity_provenance?: string;
  is_active?: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface WaterSourceCreatePayload {
  name: string;
  source_type: WaterSourceType;
  location_description?: string | null;
  seasonal_availability?: SeasonalAvailability;
  reliability?: "reliable" | "moderate" | "intermittent" | "unreliable";
  daily_available_hours?: number | null;
  irrigation_method?: "drip" | "sprinkler" | "furrow" | "flood" | "basin" | "other";
  measured_capacity_lph?: number | null;
}

export interface WaterMeasurementItem {
  id: string;
  parameter_key: string;
  original_parameter_name: string;
  original_value?: number | null;
  original_value_text?: string | null;
  original_unit: string;
  normalized_value?: number | null;
  normalized_unit?: string | null;
  analytical_method?: string | null;
  verification_status: string;
  farmer_corrected_value?: number | null;
  farmer_notes?: string | null;
  provenance: string;
}

export interface WaterMeasurementInputPayload {
  parameter_key: string;
  original_value: number;
  original_unit: string;
  original_parameter_name?: string;
  analytical_method?: string;
}

export interface WaterCalculatedIndicators {
  sar?: number | null;
  sar_status: string;
  rsc?: number | null;
  rsc_status: string;
  inputs_used: Record<string, any>;
  calculation_notes: string[];
}

export interface WaterReportDetail {
  id: string;
  farm_id: string;
  water_source_id?: string | null;
  original_filename: string;
  file_size_bytes?: number | null;
  laboratory_name?: string | null;
  lab_number?: string | null;
  report_date?: string | null;
  sample_collection_date?: string | null;
  sampling_location?: string | null;
  extraction_status: string;
  review_status: string;
  reviewed_at?: string | null;
  confirmed_at?: string | null;
  measurements: WaterMeasurementItem[];
  calculated_indices: WaterCalculatedIndicators;
  upload_timestamp: string;
}

export interface WaterRuleEvaluationItem {
  parameter_key: string;
  parameter_name: string;
  observed_value?: number | null;
  observed_unit?: string | null;
  hazard_level: string;
  hazard_title: string;
  rule_id: string;
  source_citation: string;
  applicable_standard: string;
  management_guidance: string;
  scope_and_limitations: string;
}

export interface WaterEvaluation {
  farm_id: string;
  water_source_id?: string | null;
  evaluation_timestamp: string;
  evaluations: WaterRuleEvaluationItem[];
  calculated_indices: WaterCalculatedIndicators;
  soil_drainage_caution: string;
  crop_sensitivity_overview: Record<string, string>;
  regional_cgwb_context: Record<string, string>;
  disclaimer: string;
}

// ── Satellite Intelligence ───────────────────────────────────────────────────

export interface SatelliteObservation {
  id?: string;
  farm_id: string;
  observation_date: string;
  canopy_ndvi?: number | null;
  canopy_ndmi?: number | null;
  mean_ndvi?: number | null;
  mean_ndmi?: number | null;
  median_ndvi?: number | null;
  min_ndvi?: number | null;
  max_ndvi?: number | null;
  std_ndvi?: number | null;
  product_id?: string;
  tile_id?: string;
  valid_pixel_count?: number;
  total_pixel_count?: number;
  farm_coverage_percent?: number;
  vegetation_coverage_percent?: number | null;
  cloud_masked_percent?: number | null;
  sensor?: string;
  quality_status?: string;
  quality_notes?: string;
  is_small_farm_warning?: boolean;
  raster_maps?: {
    ndvi_map_url?: string | null;
    ndmi_map_url?: string | null;
    scl_map_url?: string | null;
  };
  agronomic_interpretation?: string;
  scientific_disclaimer?: string;
}

export interface SatelliteSyncResponse {
  success: boolean;
  farm_id: string;
  synced_observations_count: number;
  latest_observation?: SatelliteObservation | null;
  copernicus_provider_status: string;
  message: string;
  agronomic_interpretation?: string;
}

// ── Crop Doctor ──────────────────────────────────────────────────────────────

export interface ChemicalTreatment {
  product: string;
  dosage_per_liter: string;
  dosage_per_acre: string;
  application_type?: string;
  spray_interval?: string;
  pre_harvest_interval_days?: number;
  notes?: string;
}

export interface BiologicalControl {
  agent: string;
  dosage: string;
  application_method: string;
  benefits?: string;
}

export interface CropDoctorDiseaseItem {
  key: string;
  crop: string;
  common_name: string;
  pathogen_type: string;
  causal_agent: string;
  severity_level: string;
  severity_score: number;
}

export interface CropDoctorStatus {
  loaded: boolean;
  model_id: string;
  error?: string | null;
}

export interface CropDoctorPrediction {
  crop: string;
  diagnosis: string;
  confidence_percent: number;
  is_healthy: boolean;
  raw_label?: string;
  pathogen_type?: string;
  causal_agent?: string;
  severity_level?: string;
  severity_score?: number;
  yield_loss_risk?: string;
  damage_symptoms?: string;
  favorable_conditions?: string;
  chemical_control?: ChemicalTreatment[];
  organic_control?: BiologicalControl[];
  cultural_ipm?: string[];
  actionable_advice?: string | string[];
  differential_diagnosis?: string;
  disclaimer: string;
}

// ── Heat Risk ────────────────────────────────────────────────────────────────

export interface HeatRiskCrop {
  crop_code: string;
  common_name: string;
  night_crit_c: number;
  stages: string[];
}

export interface HeatRiskCropsResponse {
  crops: HeatRiskCrop[];
}

export interface CropHeatRequest {
  crop_code: string;
  forecast_tmax_c: number;
  forecast_tmin_c: number;
  growth_stage?: string;
  days_after_sowing?: number;
  forecast_sun_hours?: number;
}

export interface CropHeatResponse {
  crop_code: string;
  growth_stage_code: string;
  growth_stage_name: string;
  critical_tmax_c: number;
  critical_tmin_c: number;
  forecast_tmax_c: number;
  forecast_tmin_c: number;
  hours_above_critical: number;
  warm_night_hazard: boolean;
  warm_night_penalty: number;
  cumulative_gdd: number;
  risk_category: "LOW" | "MODERATE" | "HIGH" | "SEVERE";
  risk_label: string;
  explanation: string;
  evidence_citation: string;
  methodology_note: string;
}

export interface WorkerHeatRequest {
  air_temp_c: number;
  relative_humidity_pct: number;
  wind_speed_ms?: number;
  solar_irradiance_wm2?: number;
  workload_category?: string;
  clothing_type?: string;
  is_acclimatised?: boolean;
  sun_exposure?: string;
}

export interface WorkerHeatResponse {
  wbgt_c: number;
  wbgt_effective_c: number;
  threshold_c: number;
  hazard_level: string;
  exceeds_threshold: boolean;
  work_rest_cycle: string;
  heat_index_c?: number | null;
  utci_c?: number | null;
  recommendation: string;
  methodology_note: string;
}

export interface HeatRiskDailyOutlook {
  date: string;
  day_name?: string;
  tmax_c: number;
  tmin_c: number;
  hours_above_critical: number;
  warm_night_hazard: boolean;
  risk_category: string;
}

export interface HeatRiskIntervention {
  title: string;
  description: string;
  rationale: string;
  evidence: string;
  category: string;
}

export interface FarmHeatRiskRequest {
  crop_code: string;
  sowing_date?: string | null;
  days_after_sowing?: number | null;
  growth_stage?: string | null;
  include_worker_heat?: boolean;
  workload_category?: string;
  is_acclimatised?: boolean;
  sun_exposure?: string;
}

export interface FarmHeatRiskResponse {
  farm_id: string;
  farm_name: string;
  crop_code: string;
  crop_common_name: string;
  growth_stage_code: string;
  growth_stage_name: string;
  forecast_tmax_c: number;
  forecast_tmin_c: number;
  critical_tmax_c: number;
  risk_category: string;
  risk_label: string;
  hours_above_critical: number;
  warm_night_hazard: boolean;
  cumulative_gdd: number;
  daily_outlook: HeatRiskDailyOutlook[];
  interventions: HeatRiskIntervention[];
  worker_heat?: WorkerHeatResponse;
  weather_source: string;
  provenance: string;
  limitations: string[];
  generated_at: string;
}

// ── Crops Catalogue ──────────────────────────────────────────────────────────

export interface CropCatalogSummary {
  id: string;
  common_name: string;
  scientific_name: string;
  marathi_name?: string | null;
  hindi_name?: string | null;
  category: string;
  crop_type: string;
  typical_duration_days_min?: number | null;
  typical_duration_days_max?: number | null;
  recommended_varieties?: string[] | null;
  primary_source_org?: string | null;
  degraded_mode?: boolean;
  data_source_mode?: string;
}

export type Crop = CropCatalogSummary;

export interface CropSeasonRequirement {
  season_name: string;
  is_primary_season: boolean;
  planting_window_maharashtra: string;
  harvesting_window_maharashtra: string;
  duration_days_min: number;
  duration_days_max: number;
  planting_calendar_by_region?: Record<string, string> | null;
  source_id?: string | null;
}

export interface CropSoilRequirements {
  preferred_textures: string[];
  acceptable_textures: string[];
  ph_optimum_min?: number | null;
  ph_optimum_max?: number | null;
  ph_best_suited_min?: number | null;
  ph_best_suited_max?: number | null;
  ph_tolerable_min?: number | null;
  ph_tolerable_max?: number | null;
  ph_context_notes?: string | null;
  drainage_requirement: string;
  salinity_sensitivity: string;
  min_soil_depth_cm: number;
  evidence_status?: string | null;
  unverified_parameters?: string[] | null;
  source_id?: string | null;
}

export interface CropClimateRequirements {
  temp_optimum_min_c: number;
  temp_optimum_max_c: number;
  temp_tolerable_min_c?: number | null;
  temp_tolerable_max_c?: number | null;
  annual_rainfall_min_mm?: number | null;
  annual_rainfall_max_mm?: number | null;
  frost_sensitivity: string;
  heat_sensitivity: string;
  evidence_status?: string | null;
  source_id?: string | null;
}

export interface CropWaterRequirements {
  annual_water_requirement_mm_min?: number | null;
  annual_water_requirement_mm_max?: number | null;
  rainfed_suitable: boolean;
  irrigation_dependency: string;
  critical_growth_stages: string[];
  waterlogging_sensitivity: string;
  drought_sensitivity: string;
  evidence_status?: string | null;
  source_id?: string | null;
}

export interface CropRegionalSuitability {
  taluka: string;
  district: string;
  suitability_status: string;
  agronomic_rationale: string;
  limiting_factors?: string[] | null;
  evidence_status?: string | null;
  source_id?: string | null;
}

export interface CropFullProfile {
  id: string;
  common_name: string;
  scientific_name: string;
  marathi_name?: string | null;
  hindi_name?: string | null;
  category: string;
  crop_type: string;
  typical_duration_days_min?: number | null;
  typical_duration_days_max?: number | null;
  recommended_varieties: string[];
  soil?: CropSoilRequirements | null;
  climate?: CropClimateRequirements | null;
  seasons: CropSeasonRequirement[];
  water?: CropWaterRequirements | null;
  regional_suitability: CropRegionalSuitability[];
  sources: Array<{
    id: string;
    organization: string;
    publication_title: string;
    publication_year?: number | null;
    section_or_pages?: string | null;
    evidence_quality: string;
  }>;
  degraded_mode?: boolean;
  data_source_mode?: string;
}

export type CropRequirement = CropFullProfile;

export interface MaharashtraSeasonCalendar {
  season_name: string;
  marathi_name: string;
  period_months: string;
  primary_crops: string[];
  rainfall_dependency: string;
  description: string;
}

// ── Government Schemes ───────────────────────────────────────────────────────

export interface GovernmentScheme {
  id: string;
  scheme_name: string;
  category: string;
  government_level: "Central" | "State";
  state?: string | null;
  description?: string | null;
  benefits?: string[] | null;
  eligibility?: string[] | null;
  required_documents?: string[] | null;
  application_steps?: string[] | null;
  department?: string | null;
  application_url?: string | null;
  source_url?: string | null;
  status: "ACTIVE" | "INACTIVE" | "DRAFT";
  verification_status: "VERIFIED" | "NOT_VERIFIED" | "PENDING_REVIEW";
  last_verified_date?: string | null;
}

export interface SchemeFilters {
  categories: string[];
  government_levels: string[];
  states: string[];
}

export interface SchemeAdminStatus {
  is_admin: boolean;
  user_id?: string;
  email?: string;
}

// ── Income Diversification ───────────────────────────────────────────────────

export interface IncomeOpportunity {
  opportunity_id: string;
  title: string;
  category: string;
  is_cost_saving?: boolean;
  tagline: string;
  estimated_investment_inr?: number;
  expected_payback_period?: string;
  water_requirement_level?: string;
  suitable_crops?: string[];
  actionable_guidelines?: string[];
  eligibility_notes?: string;
}

// ── Agricultural Intelligence & Advisory ─────────────────────────────────────

export interface AppliedRuleRecord {
  rule_id: string;
  domain: string;
  parameter_checked: string;
  rule_statement: string;
  condition_met: boolean;
  evidence_tier?: string;
  supporting_statement?: string;
}

export interface CitationMetadata {
  source_id: string;
  organization: string;
  publication_title: string;
  publication_year?: number;
  section_or_pages?: string;
  evidence_tier?: string;
}

export interface FollowUpQuestion {
  question_id: string;
  target_parameter: string;
  priority: number;
  question_text_en: string;
  question_text_mr: string;
  question_type: "choice" | "numeric" | "boolean" | "text" | string;
  options?: string[] | null;
  agronomic_rationale?: string;
}

export type DecisionStateCode =
  | "VERIFIED_SUITABLE"
  | "REGIONAL_SCREENING_ONLY"
  | "CONDITIONALLY_SUITABLE_PENDING_DATA"
  | "REQUIRES_REGIONAL_VALIDATION"
  | "UNSUITABLE_VERIFIED_CONSTRAINT"
  | "ABSTAIN_INSUFFICIENT_EVIDENCE";

export interface CropEvaluationOutcome {
  crop_id: string;
  common_name: string;
  scientific_name: string;
  marathi_name?: string | null;
  decision_state: DecisionStateCode | string;
  is_disqualified: boolean;
  limiting_factors: string[];
  reproductive_risk_warnings: string[];
  irrigation_guidance?: Record<string, any> | null;
  pomegranate_daily_water?: Record<string, any> | null;
  missing_information: string[];
  unsupported_parameters?: string[];
  uncertainty_notes: string[];
  suitability_rank?: number | null;
  evidence_confidence?: string | null;
  ranking_rationale?: string | null;
  applied_rules?: AppliedRuleRecord[];
  citations?: CitationMetadata[];
  explanation: string;
}

export interface FarmEvaluationRequest {
  farm_id?: string;
  latitude?: number;
  longitude?: number;
  taluka?: string;
  district?: string;
  soil_ph?: number;
  soil_organic_carbon_pct?: number;
  soil_texture?: string;
  soil_depth_cm?: number;
  drainage?: string;
  electrical_conductivity_ds_m?: number;
  irrigation_available?: boolean;
  irrigation_source?: string;
  irrigation_capacity?: string;
  target_crops?: string[];
  target_season?: string;
  proposed_sowing_date?: string;
  user_query?: string;
  language?: "en" | "mr" | string;
}

export interface StructuredAdvisoryCard {
  title: string;
  direct_answer: string;
  what_this_means?: string;
  crop_status_label?: string;
  crop_status_code?: string;
  observations?: Array<{ parameter: string; value: string; source: string; status: string }>;
  what_needs_attention?: string[];
  next_steps?: string[];
  evidence_references?: string[];
}

export interface FarmEvaluationResponse {
  decision_id: string;
  evaluated_at: string;
  input_validation_status: string;
  contradictions_detected?: string[];
  missing_parameters_flagged?: string[];
  taluka_resolved?: string;
  target_season?: string;
  language?: string;
  crop_outcomes: CropEvaluationOutcome[];
  follow_up_questions: FollowUpQuestion[];
  governance_notice?: string;
}

export interface AgriculturalExplanationResponse {
  decision_id: string;
  language: string;
  explanation_text: string;
  generation_source?: string;
  validation_passed?: boolean;
  validation_warnings?: string[];
  decision_state_summary?: Record<string, string>;
  structured_card?: StructuredAdvisoryCard;
  citations?: CitationMetadata[];
  authoritative_citations?: CitationMetadata[];
  follow_up_questions?: FollowUpQuestion[];
  governance_notice?: string;
}

export interface AgriculturalConversationResponse {
  decision_id?: string;
  language?: string;
  explanation_text?: string;
  answer?: string;
  generation_source?: string;
  validation_passed?: boolean;
  structured_card?: StructuredAdvisoryCard;
  citations?: CitationMetadata[];
  authoritative_citations?: CitationMetadata[];
  follow_up_questions?: FollowUpQuestion[];
  governance_notice?: string;
}

export interface CropSuitabilityOutcome {
  crop_code: string;
  crop_name: string;
  decision_state: string;
  confidence_tier?: string;
  limiting_factors?: string[];
  agronomic_recommendation?: string;
}

export interface CropDecisionResponse {
  decision_id: string;
  evaluated_at: string;
  farm_id?: string;
  taluka_resolved: string;
  suitable_crops: CropSuitabilityOutcome[];
  conditionally_suitable_crops: CropSuitabilityOutcome[];
  disqualified_crops: CropSuitabilityOutcome[];
  abstain_crops: CropSuitabilityOutcome[];
  top_limiting_factors: string[];
  pending_followup_questions_count: number;
}

// ── Phase 4 Deterministic Crop Recommendation Engine ─────────────────────────

export type Phase4CriterionStatus = "optimal" | "acceptable" | "marginal" | "violated" | "unknown";
export type Phase4SuitabilityState = "suitable" | "conditional" | "unsuitable" | "insufficient_evidence";
export type Phase4EvidenceConfidenceLevel = "high" | "moderate" | "low" | "insufficient";

export interface Phase4CriterionEvaluation {
  criterion_key: string;
  sub_parameter?: string | null;
  status: Phase4CriterionStatus;
  observed_value?: any;
  observed_unit?: string | null;
  observed_origin: string;
  threshold_or_range?: string | null;
  threshold_unit?: string | null;
  source_id?: string | null;
  page_or_table_ref?: string | null;
  evidence_tier?: string | null;
  is_hard_constraint: boolean;
  geographic_applicability?: string | null;
  explanation: string;
  mitigation?: string | null;
}

export interface Phase4RequiredFarmerInput {
  field_key: string;
  label: string;
  field_type: "boolean" | "choice" | "number" | "string" | string;
  allowed_values?: string[] | null;
  unit?: string | null;
  reason: string;
  affected_crops: string[];
}

export interface Phase4ZoneSubfieldEvaluation {
  zone_code?: string | null;
  zone_name?: string | null;
  soil_mapping_unit_code?: string | null;
  area_hectares: number;
  area_percent: number;
  suitability_state: Phase4SuitabilityState;
  criteria: Phase4CriterionEvaluation[];
  hard_constraint_violations: string[];
  marginal_reasons: string[];
  unresolved_reasons: string[];
}

export interface Phase4CropRecommendationCandidate {
  canonical_crop_code: string;
  english_name: string;
  scientific_name: string;
  marathi_name?: string | null;
  category: string;
  cycle_type: string;
  rank?: number | null;
  suitability_state: Phase4SuitabilityState;
  evidence_confidence: {
    level: Phase4EvidenceConfidenceLevel;
    factors: Record<string, any>;
    explanation: string;
  };
  criteria: Phase4CriterionEvaluation[];
  hard_constraint_violations: string[];
  mitigation_requirements: string[];
  missing_farmer_inputs: string[];
  missing_institutional_knowledge: string[];
  subfield_evaluations: Phase4ZoneSubfieldEvaluation[];
  area_summary: {
    suitable_area_percent: number;
    conditional_marginal_area_percent: number;
    unsuitable_area_percent: number;
    unevaluated_area_percent: number;
  };
  approved_varieties_count: number;
  source_citations: Array<{
    source_id?: string | null;
    page_or_table_ref?: string | null;
    evidence_tier?: string | null;
    geographic_applicability?: string | null;
  }>;
  ranking_key_breakdown: Record<string, any>;
  explanation: string;
}

export interface RecommendationEvaluateRequest {
  farm_id?: string;
  analysis_date?: string;
  manual_season_code?: string;
  target_crops?: string[];
  parent_run_id?: string;
  farmer_inputs?: Record<string, any>;
  include_live_soil_raster?: boolean;
}

export interface RecommendationRunResponse {
  run_id: string;
  parent_run_id?: string | null;
  farm_id?: string | null;
  evaluated_at: string;
  analysis_date: string;
  engine_version: string;
  knowledge_snapshot_version: string;
  input_hash: string;
  evidence_snapshot_hash: string;
  season_context: {
    selected_season?: string | null;
    derived_season?: string | null;
    effective_season?: string | null;
    derivation_status: string;
    calendar_source?: string | null;
    note: string;
  };
  spatial_summary: Record<string, any>;
  ranked_recommendations: Phase4CropRecommendationCandidate[];
  hard_excluded_candidates: Phase4CropRecommendationCandidate[];
  insufficient_evidence_candidates: Phase4CropRecommendationCandidate[];
  required_farmer_inputs: Phase4RequiredFarmerInput[];
  unresolved_crop_aliases: Array<Record<string, any>>;
  evidence_gate_summary: Record<string, any>;
  governance_notice: string;
}

export interface RecommendationHistoryItem {
  run_id: string;
  parent_run_id?: string | null;
  farm_id?: string | null;
  evaluated_at: string;
  analysis_date: string;
  engine_version: string;
  knowledge_snapshot_version: string;
  season_code?: string | null;
  ranked_count: number;
  excluded_count: number;
  insufficient_evidence_count: number;
  top_crops: string[];
}

// ── Phase 5A Agronomic Evidence Activation Admin ─────────────────────────────

export interface OfficialEvidenceSource {
  id: string;
  source_key: string;
  source_name: string;
  publisher: string;
  source_category: string;
  institution_type: string;
  source_url?: string | null;
  source_type?: string | null;
  publication_year?: number | null;
  geographic_coverage: string;
  temporal_resolution?: string | null;
  spatial_resolution?: string | null;
  licence_name: string;
  licence_url?: string | null;
  licence_status: string;
  rights_status?: string;
  rights_holder?: string | null;
  licence_identifier?: string | null;
  permission_evidence?: string | null;
  permission_evidence_uri?: string | null;
  permitted_use?: string | null;
  commercial_use_allowed?: boolean;
  derivative_works_allowed?: boolean;
  excerpt_allowed?: boolean;
  attribution_requirements?: string | null;
  territorial_restrictions?: string | null;
  rights_expiry_date?: string | null;
  rights_verified_by?: string | null;
  rights_verified_at?: string | null;
  rights_conflict_flag?: boolean;
  rights_conflict_notes?: string | null;
  third_party_materials_restricted?: boolean;
  third_party_materials_notes?: string | null;
  access_status: string;
  permitted_usage?: string | null;
  attribution_requirement?: string | null;
  redistribution_allowed: boolean;
  ingestion_status: string;
  language_code?: string;
  last_ingestion_error?: string | null;
  last_attempted_at?: string | null;
  last_succeeded_at?: string | null;
  operational_licence_eligible: boolean;
  operational_licence_note: string;
  versions_count: number;
  notes?: string | null;
}

export interface IngestedSourceDocument {
  id: string;
  dataset_version_id: string;
  source_key: string;
  source_url?: string | null;
  licence_status: string;
  document_title: string;
  publisher_institution: string;
  filename: string;
  mime_type: string;
  content_sha256: string;
  page_count: number;
  ocr_pages_count: number;
  fetch_status?: string | null;
  created_at: string;
}

export interface DocumentPreviewResponse {
  document_id: string;
  document_title: string;
  publisher_institution: string;
  source_key?: string | null;
  source_url?: string | null;
  licence_status: string;
  preview_available: boolean;
  unavailable_reason?: string | null;
  page_count: number;
  ocr_pages_count?: number;
  pages: Array<{
    page_number: number;
    text: string;
    extraction_mode?: string;
    ocr_status?: string;
  }>;
}

export interface ActivationCandidate {
  id: string;
  document_id: string;
  document_title: string;
  publisher_institution: string;
  source_key: string;
  source_url?: string | null;
  licence_status: string;
  rights_status?: string;
  rights_conflict_flag?: boolean;
  rights_expiry_date?: string | null;
  licence_name: string;
  attribution_requirement?: string | null;
  contains_third_party_material?: boolean;
  third_party_rights_note?: string | null;
  ai_generated_fraction_note?: string | null;
  blocked_approval_reason?: string | null;
  operationally_eligible?: boolean;
  review_status: string;
  candidate_fact_type?: string | null;
  crop_name_raw?: string | null;
  canonical_crop_code?: string | null;
  ambiguous_crop_flag: boolean;
  variety?: string | null;
  extracted_value_raw?: string | null;
  extracted_value_normalized?: string | null;
  extracted_unit?: string | null;
  missing_unit_flag: boolean;
  evidence_tier: string;
  temporal_status: string;
  applicable_year?: number | null;
  agro_climatic_zone_raw?: string | null;
  agro_climatic_zone_code?: string | null;
  zone_mapping_status: string;
  source_region_zone?: string | null;
  taluka_exceptions?: string | null;
  evidence_category?: string;
  language_code?: string;
  geography_original?: string | null;
  district_applicability?: string | null;
  vidarbha_districts?: string[] | null;
  uncertain_geography_flag: boolean;
  season?: string | null;
  sowing_window?: string | null;
  page_or_table_ref: string;
  supporting_passage: string;
  extraction_method: string;
  conflict_flags?: string[] | null;
  promoted_fact_id?: string | null;
  promoted_variety_id?: string | null;
  promoted_rotation_id?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  review_notes?: string | null;
  audit_trail: Array<{
    previous_status?: string | null;
    new_status: string;
    actor_id: string;
    actor_email?: string | null;
    comment?: string | null;
    created_at: string;
  }>;
}

export interface ActivationReviewPayload {
  action: "approve" | "reject" | "request_correction";
  reason: string;
  evidence_tier?: "tier_1" | "tier_2" | "tier_3";
  is_hard_constraint?: boolean;
  reviewed_canonical_crop_code?: string;
  reviewed_zone_code?: string;
  reviewed_district_applicability?: string;
  reviewed_value_normalized?: string;
  reviewed_unit?: string;
  reviewed_temporal_status?: "current_confirmed" | "archived_2025" | "historical_unconfirmed";
}

export interface ActivationCropReadinessItem {
  canonical_crop_code: string;
  english_name: string;
  category: string;
  is_priority_cohort: boolean;
  is_vidarbha_batch1_priority?: boolean;
  catalogue_status: string;
  passes_phase4_gate: boolean;
  approved_active_facts_count: number;
  pending_candidates_count: number;
  contingency_candidates_count?: number;
  archived_or_stale_count: number;
  covered_dimensions: string[];
  missing_dimensions: string[];
}

export interface ActivationReadinessReport {
  filters: { zone_code?: string | null; district?: string | null; target_year: number };
  total_canonical_crops: number;
  crops_passing_phase4_gate: number;
  crops_with_insufficient_evidence: number;
  priority_cohort: ActivationCropReadinessItem[];
  vidarbha_batch1_cohort?: ActivationCropReadinessItem[];
  all_crops: ActivationCropReadinessItem[];
  licensing_blockers: Array<{
    source_key: string;
    source_name: string;
    licence_status: string;
    source_url?: string | null;
  }>;
  contingency_candidates_count?: number;
  source_ingestion_statuses?: Array<{
    source_key: string;
    source_name: string;
    language_code?: string;
    ingestion_status: string;
    access_status: string;
    licence_status: string;
    last_ingestion_error?: string | null;
    last_attempted_at?: string | null;
    last_succeeded_at?: string | null;
  }>;
  vidarbha_districts_supported: string[];
  source_readiness_matrix?: Array<{
    source_key: string;
    source_name: string;
    source_url?: string | null;
    rights_status: string;
    rights_conflict_flag: boolean;
    rights_expiry_date?: string | null;
    last_ingestion_error?: string | null;
    document_accessible: boolean;
    document_ingested: boolean;
    facts_extracted: boolean;
    rights_verified: boolean;
    facts_reviewed: boolean;
    operationally_approved: boolean;
    documents_count: number;
    candidates_extracted_count: number;
    candidates_reviewed_count: number;
    operationally_approved_facts_count: number;
    rights_gate_note: string;
  }>;
  rights_conflict_sources?: Array<Record<string, any>>;
}

export interface SourceRightsVerificationPayload {
  rights_status:
    | "unverified"
    | "permission_pending"
    | "permission_granted"
    | "restricted_noncommercial"
    | "permission_denied"
    | "expired"
    | "superseded";
  action?: string;
  reason: string;
  dataset_version_id?: string;
  rights_holder?: string;
  licence_identifier?: string;
  licence_url?: string;
  permission_evidence?: string;
  permission_evidence_uri?: string;
  permitted_use?: string;
  commercial_use_allowed?: boolean;
  derivative_works_allowed?: boolean;
  excerpt_allowed?: boolean;
  redistribution_allowed?: boolean;
  attribution_requirements?: string;
  territorial_restrictions?: string;
  rights_expiry_date?: string;
  third_party_materials_restricted?: boolean;
  third_party_materials_notes?: string;
  resolve_conflict?: boolean;
}

export interface VidarbhaBatchRunResult {
  batch_name: string;
  total_sources_targeted: number;
  succeeded_count: number;
  deduplicated_count: number;
  skipped_already_ingested_count: number;
  failed_count: number;
  total_candidates_extracted: number;
  results: Array<{
    source_key: string;
    status: string;
    language_code?: string;
    licence_status?: string;
    document_id?: string | null;
    page_count?: number;
    ocr_pages_count?: number;
    candidates_extracted: number;
    error?: string | null;
  }>;
  readiness_summary: {
    crops_passing_phase4_gate: number;
    vidarbha_batch1_cohort: ActivationCropReadinessItem[];
    contingency_candidates_count: number;
  };
}
