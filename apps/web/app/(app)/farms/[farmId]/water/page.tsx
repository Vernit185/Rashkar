"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  Droplets,
  FileUp,
  FlaskConical,
  Loader2,
  Plus,
  Waves,
} from "lucide-react";
import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { waterApi } from "@/lib/api/client";
import { useFarm } from "@/lib/farm-context";
import type {
  SeasonalAvailability,
  WaterEvaluation,
  WaterReportDetail,
  WaterSource,
  WaterSourceType,
} from "@/lib/api/types";

export default function WaterPage() {
  const params = useParams();
  const { selectedFarmId, farms } = useFarm();

  const paramFarmId = (params?.farmId as string) || "current";
  const actualFarmId =
    paramFarmId === "current"
      ? selectedFarmId || (farms.length > 0 ? farms[0].id : null)
      : paramFarmId;

  const currentFarm = farms.find((f) => f.id === actualFarmId);

  const [sources, setSources] = useState<WaterSource[]>([]);
  const [evaluation, setEvaluation] = useState<WaterEvaluation | null>(null);
  const [loading, setLoading] = useState(true);
  const [addingSource, setAddingSource] = useState(false);
  const [showAddForm, setShowAddForm] = useState(false);

  const [newSourceName, setNewSourceName] = useState("");
  const [newSourceType, setNewSourceType] = useState<WaterSourceType>("open_well");
  const [newSourceAvailability, setNewSourceAvailability] = useState<SeasonalAvailability>("perennial");
  const [error, setError] = useState<string | null>(null);

  // Report upload & manual measurement state
  const [uploadingReport, setUploadingReport] = useState(false);
  const [activeReport, setActiveReport] = useState<WaterReportDetail | null>(null);
  const [manualEc, setManualEc] = useState("");
  const [manualPh, setManualPh] = useState("");
  const [manualBoron, setManualBoron] = useState("");
  const [confirmingReport, setConfirmingReport] = useState(false);

  const loadWaterData = async (farmId: string) => {
    try {
      setLoading(true);
      setError(null);
      const [srcRes, evalRes] = await Promise.allSettled([
        waterApi.listSources(farmId),
        waterApi.getEvaluation(farmId),
      ]);

      if (srcRes.status === "fulfilled") setSources(srcRes.value);
      if (evalRes.status === "fulfilled") setEvaluation(evalRes.value);
    } catch (err: any) {
      setError(err?.message || "Failed to load water data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (actualFarmId) {
      loadWaterData(actualFarmId);
    } else {
      setLoading(false);
    }
  }, [actualFarmId]);

  const handleCreateSource = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!actualFarmId || !newSourceName.trim()) return;

    try {
      setAddingSource(true);
      setError(null);
      await waterApi.createSource(actualFarmId, {
        name: newSourceName.trim(),
        source_type: newSourceType,
        seasonal_availability: newSourceAvailability,
      });
      setNewSourceName("");
      setShowAddForm(false);
      await loadWaterData(actualFarmId);
    } catch (err: any) {
      setError(err?.message || "Failed to add water source");
    } finally {
      setAddingSource(false);
    }
  };

  const handleReportUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !actualFarmId) return;
    try {
      setUploadingReport(true);
      setError(null);
      const detail = await waterApi.uploadReport(
        actualFarmId,
        file,
        sources[0]?.id,
      );
      setActiveReport(detail);
    } catch (err: any) {
      setError(err?.message || "Water report upload failed");
    } finally {
      setUploadingReport(false);
      e.target.value = "";
    }
  };

  const handleConfirmManualMeasurements = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!actualFarmId || !activeReport) return;

    const manualEntries = [];
    if (manualEc.trim()) {
      manualEntries.push({ parameter_key: "electrical_conductivity", original_value: Number(manualEc), original_unit: "dS/m" });
    }
    if (manualPh.trim()) {
      manualEntries.push({ parameter_key: "ph", original_value: Number(manualPh), original_unit: "pH" });
    }
    if (manualBoron.trim()) {
      manualEntries.push({ parameter_key: "boron", original_value: Number(manualBoron), original_unit: "mg/L" });
    }

    if (activeReport.measurements.length === 0 && manualEntries.length === 0) {
      setError("Enter at least one genuine laboratory measurement before confirming.");
      return;
    }

    try {
      setConfirmingReport(true);
      setError(null);
      await waterApi.confirmReport(actualFarmId, activeReport.id, {
        manual_measurements: manualEntries,
      });
      setActiveReport(null);
      setManualEc("");
      setManualPh("");
      setManualBoron("");
      await loadWaterData(actualFarmId);
    } catch (err: any) {
      setError(err?.message || "Failed to confirm water report measurements");
    } finally {
      setConfirmingReport(false);
    }
  };

  const getHazardBadgeClass = (level: string) => {
    const l = (level || "").toUpperCase();
    if (l === "LOW" || l === "SAFE") return "bg-[#edf5ed] text-forest border-0 font-bold";
    if (l === "MEDIUM" || l === "MARGINAL") return "bg-amber-100 text-amber-900 border-0 font-bold";
    if (l === "UNVERIFIED") return "bg-slate-100 text-slate-700 border-0 font-bold";
    return "bg-red-50 text-red-700 border-0 font-bold";
  };

  if (!actualFarmId) {
    return (
      <div className="py-16 text-center">
        <Droplets size={40} className="mx-auto text-muted" />
        <h2 className="mt-4 text-xl font-bold">Select a Farm</h2>
        <p className="mt-1 text-sm text-muted">Choose a farm to inspect its water sources and quality evaluations.</p>
        <Button asChild className="mt-4">
          <Link href="/farms">Go to Farms</Link>
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-7">
      <PageHeader
        eyebrow="Hydrology & irrigation"
        title={`Water Intelligence · ${currentFarm?.name || "Farm"}`}
        description="Registered irrigation sources and BIS IS 11624:2019 / CSSRI water quality compliance evaluations."
        backHref={actualFarmId ? `/farms/${actualFarmId}` : "/farms"}
        actions={
          <div className="flex items-center gap-2">
            <label className="cursor-pointer inline-flex items-center gap-1.5 rounded-xl border border-line bg-white px-3 py-2 text-xs font-bold text-ink hover:bg-canvas">
              <FileUp size={15} />
              <span>{uploadingReport ? "Uploading..." : "Upload Water Report"}</span>
              <input
                type="file"
                accept=".pdf,.jpg,.jpeg,.png"
                onChange={handleReportUpload}
                className="hidden"
                disabled={uploadingReport}
              />
            </label>
            <Button onClick={() => setShowAddForm((v) => !v)} className="bg-forest">
              <Plus size={16} /> {showAddForm ? "Close Form" : "Add Water Source"}
            </Button>
          </div>
        }
      />

      {error && (
        <div className="rounded-xl bg-red-50 p-4 text-xs text-red-800 border border-red-200">
          {error}
        </div>
      )}

      {/* ── Active Uploaded Report Manual Confirmation ── */}
      {activeReport && (
        <Card className="border-amber-300 bg-amber-50/30">
          <CardContent className="p-6 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-extrabold text-ink">
                  Verify Water Lab Report: {activeReport.original_filename}
                </h3>
                <p className="text-xs text-muted">
                  Status: {activeReport.extraction_status} · {activeReport.measurements.length} extracted parameter(s)
                </p>
              </div>
              <Badge variant="outline">{activeReport.review_status}</Badge>
            </div>

            <form onSubmit={handleConfirmManualMeasurements} className="grid gap-3 sm:grid-cols-3">
              <label className="block">
                <span className="text-xs font-bold text-ink block mb-1">Water EC (dS/m)</span>
                <Input
                  type="number"
                  step="0.01"
                  value={manualEc}
                  onChange={(e) => setManualEc(e.target.value)}
                  placeholder="e.g. 1.25"
                />
              </label>
              <label className="block">
                <span className="text-xs font-bold text-ink block mb-1">Water pH</span>
                <Input
                  type="number"
                  step="0.01"
                  value={manualPh}
                  onChange={(e) => setManualPh(e.target.value)}
                  placeholder="e.g. 7.4"
                />
              </label>
              <label className="block">
                <span className="text-xs font-bold text-ink block mb-1">Boron (mg/L)</span>
                <Input
                  type="number"
                  step="0.01"
                  value={manualBoron}
                  onChange={(e) => setManualBoron(e.target.value)}
                  placeholder="e.g. 0.5"
                />
              </label>
              <div className="sm:col-span-3 flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setActiveReport(null)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={confirmingReport} className="bg-forest">
                  {confirmingReport ? "Confirming..." : "Confirm Verified Lab Measurements"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      {/* ── Add Water Source Form ── */}
      {showAddForm && (
        <Card className="border-leaf/60 bg-[#f9fbf9]">
          <CardContent className="p-6">
            <h3 className="text-sm font-extrabold text-ink mb-4">Register New Water Source</h3>
            <form onSubmit={handleCreateSource} className="grid gap-4 sm:grid-cols-3">
              <label className="block">
                <span className="text-xs font-bold text-ink block mb-1">Source Name</span>
                <Input
                  value={newSourceName}
                  onChange={(e) => setNewSourceName(e.target.value)}
                  placeholder="e.g. Well No. 2, Canal Gate 14"
                  required
                />
              </label>

              <label className="block">
                <span className="text-xs font-bold text-ink block mb-1">Source Type</span>
                <Select
                  value={newSourceType}
                  onValueChange={(val: WaterSourceType) => setNewSourceType(val)}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="open_well">Open Dug Well</SelectItem>
                    <SelectItem value="borewell">Deep Borewell</SelectItem>
                    <SelectItem value="canal">Canal Irrigation</SelectItem>
                    <SelectItem value="farm_pond">Farm Pond (Shet-tale)</SelectItem>
                    <SelectItem value="river">River Lift</SelectItem>
                    <SelectItem value="reservoir">Reservoir</SelectItem>
                    <SelectItem value="rainwater_harvesting">Rainwater Harvesting</SelectItem>
                    <SelectItem value="other">Other</SelectItem>
                  </SelectContent>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs font-bold text-ink block mb-1">Seasonal Availability</span>
                <Select
                  value={newSourceAvailability}
                  onValueChange={(v: SeasonalAvailability) => setNewSourceAvailability(v)}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="perennial">Perennial (Year-round)</SelectItem>
                    <SelectItem value="summer_dry">Seasonal (Dry in Summer)</SelectItem>
                    <SelectItem value="seasonal_monsoon">Seasonal Monsoon</SelectItem>
                    <SelectItem value="seasonal_winter">Seasonal Winter</SelectItem>
                    <SelectItem value="kharif_only">Kharif Only</SelectItem>
                    <SelectItem value="rabi_only">Rabi Only</SelectItem>
                  </SelectContent>
                </Select>
              </label>

              <div className="sm:col-span-3 flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" onClick={() => setShowAddForm(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={addingSource} className="bg-forest">
                  {addingSource ? (
                    <>
                      <Loader2 size={15} className="animate-spin" /> Saving...
                    </>
                  ) : (
                    "Save Water Source"
                  )}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      {loading ? (
        <div className="py-24 text-center">
          <Loader2 size={32} className="mx-auto animate-spin text-leaf" />
          <p className="mt-4 text-sm text-muted">Retrieving water assets and evaluations...</p>
        </div>
      ) : (
        <div className="space-y-6">
          {/* ── Registered Water Sources ── */}
          <Card>
            <CardContent className="p-6">
              <div className="flex items-center justify-between pb-4 border-b border-line">
                <div>
                  <h3 className="text-base font-extrabold text-ink">Registered Irrigation Sources</h3>
                  <p className="text-xs text-muted">Infrastructure recorded for this farm boundary</p>
                </div>
                <Badge variant="outline" className="text-[10px]">
                  {sources.length} Sources
                </Badge>
              </div>

              {sources.length === 0 ? (
                <div className="py-10 text-center text-xs text-muted">
                  <Waves size={30} className="mx-auto text-muted/50 mb-2" />
                  No water sources registered yet. Click &ldquo;Add Water Source&rdquo; above.
                </div>
              ) : (
                <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {sources.map((src) => (
                    <div
                      key={src.id}
                      className="rounded-2xl border border-line bg-canvas p-4 flex flex-col justify-between"
                    >
                      <div>
                        <div className="flex items-center justify-between">
                          <span className="text-sm font-extrabold text-ink">{src.name}</span>
                          <Badge variant="outline" className="text-[10px] capitalize">
                            {src.source_type.replace(/_/g, " ")}
                          </Badge>
                        </div>
                        <p className="mt-2 text-xs text-muted capitalize">
                          Availability: {src.seasonal_availability.replace(/_/g, " ")}
                        </p>
                        <p className="mt-1 text-xs text-muted capitalize">
                          Method: {src.irrigation_method.replace(/_/g, " ")} · Reliability: {src.reliability}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* ── Quality Evaluation ── */}
          {evaluation && evaluation.evaluations && evaluation.evaluations.length > 0 ? (
            <Card>
              <CardContent className="p-6 space-y-4">
                <div className="flex items-center justify-between pb-4 border-b border-line">
                  <div>
                    <h3 className="text-base font-extrabold text-ink">BIS IS 11624:2019 &amp; CSSRI Quality Assessment</h3>
                    <p className="text-xs text-muted">Rule-by-rule assessment based on confirmed EC, SAR, RSC, Boron &amp; pH</p>
                  </div>
                  <Badge variant="outline" className="text-[10px]">
                    {evaluation.evaluations.length} Rules Evaluated
                  </Badge>
                </div>

                {/* Calculated SAR / RSC */}
                <div className="grid gap-3 sm:grid-cols-2 text-xs">
                  <div className="rounded-xl border border-line bg-canvas p-3">
                    <span className="font-bold text-ink block">Sodium Adsorption Ratio (SAR)</span>
                    <span className="text-muted">
                      {evaluation.calculated_indices.sar != null
                        ? `${evaluation.calculated_indices.sar} (${evaluation.calculated_indices.sar_status})`
                        : `Not calculated (${evaluation.calculated_indices.sar_status})`}
                    </span>
                  </div>
                  <div className="rounded-xl border border-line bg-canvas p-3">
                    <span className="font-bold text-ink block">Residual Sodium Carbonate (RSC)</span>
                    <span className="text-muted">
                      {evaluation.calculated_indices.rsc != null
                        ? `${evaluation.calculated_indices.rsc} meq/L (${evaluation.calculated_indices.rsc_status})`
                        : `Not calculated (${evaluation.calculated_indices.rsc_status})`}
                    </span>
                  </div>
                </div>

                <div className="space-y-3">
                  {evaluation.evaluations.map((item) => (
                    <div key={item.rule_id} className="rounded-xl border border-line bg-white p-3.5 text-xs space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-ink">{item.parameter_name}</span>
                        <Badge className={getHazardBadgeClass(item.hazard_level)}>
                          {item.hazard_level}
                        </Badge>
                      </div>
                      <p className="font-semibold text-ink/90">
                        {item.hazard_title}
                        {item.observed_value != null && ` (${item.observed_value} ${item.observed_unit || ""})`}
                      </p>
                      <p className="text-muted">{item.management_guidance}</p>
                      <p className="text-[10px] text-muted/80">{item.source_citation}</p>
                    </div>
                  ))}
                </div>

                <p className="text-[11px] text-muted pt-2">{evaluation.soil_drainage_caution}</p>
                <p className="text-[11px] text-muted italic">{evaluation.disclaimer}</p>
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardContent className="p-8 text-center text-xs text-muted">
                <FlaskConical size={28} className="mx-auto text-muted/60 mb-2" />
                <p className="font-bold text-ink text-sm">No Laboratory Water Test Confirmed</p>
                <p className="mt-1 max-w-md mx-auto">
                  Upload a laboratory water report or enter verified measurements above before BIS IS 11624:2019 safety limits can be evaluated.
                </p>
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
