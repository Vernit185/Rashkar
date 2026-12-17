"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { AlertCircle, Check, Loader2, Trash2, MapPin } from "lucide-react";
import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { farmsApi } from "@/lib/api/client";
import { useFarm } from "@/lib/farm-context";
import type { Farm } from "@/lib/api/types";
import { FarmMap } from "@/components/dynamic-farm-map";
import {
  geoJSONGeometryToLatLngs,
  latLngToGeoJSONPoint,
  latLngsToGeoJSONPolygon,
  validateFarmPolygon,
  calculateGeodesicAreaHectares,
  formatAreaPreview,
} from "@/lib/geo-utils";

export default function EditFarmPage() {
  const params = useParams();
  const router = useRouter();
  const { selectedFarmId, farms, refreshFarms, setSelectedFarmId } = useFarm();

  const paramFarmId = (params?.farmId as string) || "current";
  const actualFarmId =
    paramFarmId === "current"
      ? selectedFarmId || (farms.length > 0 ? farms[0].id : null)
      : paramFarmId;

  const [farm, setFarm] = useState<Farm | null>(null);
  const [name, setName] = useState("");
  const [village, setVillage] = useState("");
  const [taluka, setTaluka] = useState("");
  const [district, setDistrict] = useState("");
  const [irrigationType, setIrrigationType] = useState("irrigated");
  const [waterSource, setWaterSource] = useState("canal");
  const [captureMode, setCaptureMode] = useState<"polygon" | "point">("polygon");
  const [declaredAreaAcres, setDeclaredAreaAcres] = useState("");

  // Farm boundary polygon points or single point: [latitude, longitude][]
  const [boundaryPoints, setBoundaryPoints] = useState<[number, number][]>([]);
  const [areaPreview, setAreaPreview] = useState(formatAreaPreview(0));

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    if (!actualFarmId) {
      setLoading(false);
      return;
    }

    async function fetchFarm() {
      try {
        setLoading(true);
        const data = await farmsApi.get(actualFarmId!);
        setFarm(data);
        setName(data.name);
        setVillage(data.village || "");
        setTaluka(data.taluka || "");
        setDistrict(data.district || "");
        setIrrigationType(data.irrigation_type || "irrigated");
        setWaterSource(data.water_source || "canal");
        setCaptureMode(data.geometry_type === "Point" || data.geometry?.type === "Point" ? "point" : "polygon");
        setDeclaredAreaAcres(data.declared_area_acres ? String(data.declared_area_acres) : "");

        // Populate geometry from backend GeoJSON (Point, Polygon, or MultiPolygon)
        if (data.geometry) {
          const latLngs = geoJSONGeometryToLatLngs(data.geometry);
          setBoundaryPoints(latLngs);
          const ha = data.geometry.type === "Point" ? 0 : calculateGeodesicAreaHectares(latLngs);
          setAreaPreview(formatAreaPreview(ha));
        }
      } catch (err: any) {
        setError(err?.message || "Failed to load farm details");
      } finally {
        setLoading(false);
      }
    }

    fetchFarm();
  }, [actualFarmId]);

  const handleUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!actualFarmId) return;

    if (!name.trim()) {
      setError("Farm name is required.");
      return;
    }

    if (captureMode === "point") {
      if (boundaryPoints.length < 1) {
        setError("Place a farm pin or enter WGS84 coordinates before saving.");
        return;
      }
    } else if (boundaryPoints.length > 0) {
      const validation = validateFarmPolygon(boundaryPoints);
      if (!validation.isValid) {
        setError(validation.error || "Please draw a valid boundary polygon with at least 3 points.");
        return;
      }
    }

    const parsedDeclaredAcres = declaredAreaAcres.trim() ? Number(declaredAreaAcres) : undefined;
    if (parsedDeclaredAcres !== undefined && (!Number.isFinite(parsedDeclaredAcres) || parsedDeclaredAcres <= 0)) {
      setError("Declared farm area must be a positive number in acres.");
      return;
    }

    try {
      setSaving(true);
      setError(null);
      setSuccess(false);

      const updatePayload: any = {
        name: name.trim(),
        village: village.trim() || null,
        taluka: taluka.trim() || null,
        district: district.trim() || null,
        irrigation_type: irrigationType,
        water_source: waterSource,
        ...(parsedDeclaredAcres !== undefined ? { declared_area_acres: parsedDeclaredAcres } : {}),
      };

      if (captureMode === "point" && boundaryPoints.length >= 1) {
        updatePayload.geometry = latLngToGeoJSONPoint(boundaryPoints[0][0], boundaryPoints[0][1]);
      } else if (captureMode === "polygon" && boundaryPoints.length >= 3) {
        updatePayload.geometry = latLngsToGeoJSONPolygon(boundaryPoints);
      }

      await farmsApi.update(actualFarmId, updatePayload);
      await refreshFarms();
      setSuccess(true);
      setTimeout(() => {
        router.push(`/farms/${actualFarmId}`);
      }, 800);
    } catch (err: any) {
      setError(err?.message || "Failed to update farm details");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!actualFarmId) return;
    if (!confirm(`Are you sure you want to delete "${name}"? This cannot be undone.`)) {
      return;
    }

    try {
      setDeleting(true);
      await farmsApi.delete(actualFarmId);
      await refreshFarms();
      setSelectedFarmId(null);
      router.push("/farms");
    } catch (err: any) {
      alert(`Delete failed: ${err?.message || "Unknown error"}`);
      setDeleting(false);
    }
  };

  if (loading) {
    return (
      <div className="py-24 text-center">
        <Loader2 size={32} className="mx-auto animate-spin text-leaf" />
        <p className="mt-4 text-sm text-muted">Loading farm details...</p>
      </div>
    );
  }

  if (!farm) {
    return (
      <div className="py-16 text-center">
        <p className="text-sm text-muted">Farm not found.</p>
        <Button asChild className="mt-4">
          <Link href="/farms">Back to Farms</Link>
        </Button>
      </div>
    );
  }

  const isDirty = farm
    ? name !== farm.name ||
      village !== (farm.village || "") ||
      taluka !== (farm.taluka || "Baramati")
    : false;

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <PageHeader
        title={`Edit ${farm.name}`}
        description="Update parcel identification, boundary coordinates, irrigation, and water source."
        backHref={`/farms/${farm.id}`}
        confirmDirty={true}
        isDirty={isDirty}
      />

      {error && (
        <div className="flex items-start gap-3 rounded-xl bg-red-50 p-4 text-xs text-red-800 border border-red-200">
          <AlertCircle size={17} className="shrink-0 text-red-600" />
          <p>{error}</p>
        </div>
      )}

      {success && (
        <div className="flex items-center gap-3 rounded-xl bg-green-50 p-4 text-xs text-green-800 border border-green-200">
          <Check size={17} className="text-leaf" />
          <p>Farm updated successfully. Redirecting...</p>
        </div>
      )}

      <Card>
        <CardContent className="p-6">
          <form onSubmit={handleUpdate} className="space-y-5">
            <label className="block">
              <span className="mb-2 block text-sm font-extrabold text-ink">Farm Name</span>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                placeholder="Farm name"
              />
            </label>

            <div className="grid gap-4 sm:grid-cols-3">
              <label className="block">
                <span className="mb-2 block text-sm font-extrabold text-ink">District</span>
                <Input
                  value={district}
                  onChange={(e) => setDistrict(e.target.value)}
                  placeholder="District name"
                />
              </label>

              <label className="block">
                <span className="mb-2 block text-sm font-extrabold text-ink">Taluka</span>
                <Input
                  value={taluka}
                  onChange={(e) => setTaluka(e.target.value)}
                  placeholder="Taluka / Tehsil name"
                />
              </label>

              <label className="block">
                <span className="mb-2 block text-sm font-extrabold text-ink">Village</span>
                <Input
                  value={village}
                  onChange={(e) => setVillage(e.target.value)}
                  placeholder="Village name"
                />
              </label>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block">
                <span className="mb-2 block text-sm font-extrabold text-ink">Irrigation Type</span>
                <Select value={irrigationType} onValueChange={setIrrigationType}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="irrigated">Irrigated (Perennial)</SelectItem>
                    <SelectItem value="mixed">Mixed (Seasonal)</SelectItem>
                    <SelectItem value="rainfed">Rainfed (Dryland)</SelectItem>
                  </SelectContent>
                </Select>
              </label>

              <label className="block">
                <span className="mb-2 block text-sm font-extrabold text-ink">Water Source</span>
                <Select value={waterSource} onValueChange={setWaterSource}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="canal">Canal</SelectItem>
                    <SelectItem value="well">Open Well</SelectItem>
                    <SelectItem value="borewell">Borewell</SelectItem>
                    <SelectItem value="river">River</SelectItem>
                    <SelectItem value="farm_pond">Farm Pond</SelectItem>
                    <SelectItem value="rainfall">Rainfall</SelectItem>
                  </SelectContent>
                </Select>
              </label>
            </div>

            {/* ── Farm Boundary Editor Section ── */}
            <div className="space-y-3 pt-3 border-t border-line">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="text-sm font-extrabold text-ink">Field Boundary Polygon</span>
                  <p className="text-xs text-muted">
                    Tap to add new corners or drag numbered pins to adjust existing parcel corners.
                  </p>
                </div>
                {boundaryPoints.length >= 3 ? (
                  <Badge className="bg-leaf text-white border-0 text-xs">
                    {boundaryPoints.length} corners • {areaPreview.haText} ({areaPreview.acresText})
                  </Badge>
                ) : (
                  <Badge variant="outline" className="border-amber-300 bg-amber-50 text-amber-800 text-xs">
                    Boundary incomplete
                  </Badge>
                )}
              </div>

              <FarmMap
                initialPoints={boundaryPoints}
                defaultTaluka={taluka || undefined}
                captureMode={captureMode}
                onModeChange={setCaptureMode}
                onChange={(pts, preview) => {
                  setBoundaryPoints(pts);
                  setAreaPreview(formatAreaPreview(preview.hectares));
                }}
                height="h-[380px] sm:h-[440px]"
              />

              <div className="rounded-xl border border-line bg-white p-3 text-xs">
                <label className="block">
                  <span className="font-bold text-ink">Farmer-Declared Area (Acres, Optional)</span>
                  <span className="block text-[11px] text-muted mt-0.5 mb-2">
                    Stored separately from polygon-calculated geodesic area; never modifies geometry.
                  </span>
                  <Input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={declaredAreaAcres}
                    onChange={(e) => setDeclaredAreaAcres(e.target.value)}
                    placeholder="e.g. 2.50"
                    className="max-w-xs h-8 text-xs"
                  />
                </label>
              </div>

              {farm.calculated_area_acres ? (
                <div className="rounded-xl border border-line bg-canvas p-3 text-xs text-muted flex items-center justify-between">
                  <span>Currently registered PostGIS area:</span>
                  <span className="font-bold text-ink">
                    {farm.calculated_area_hectares?.toFixed(2)} ha ({farm.calculated_area_acres?.toFixed(2)} acres)
                  </span>
                </div>
              ) : null}
            </div>

            <div className="pt-4 border-t border-line flex items-center justify-between">
              <Button
                type="button"
                variant="ghost"
                onClick={handleDelete}
                disabled={deleting || saving}
                className="text-red-600 hover:bg-red-50"
              >
                <Trash2 size={16} /> Delete Farm
              </Button>

              <div className="flex gap-2">
                <Button variant="secondary" asChild>
                  <Link href={`/farms/${farm.id}`}>Cancel</Link>
                </Button>
                <Button type="submit" disabled={saving || deleting} className="bg-forest">
                  {saving ? (
                    <>
                      <Loader2 size={16} className="animate-spin" /> Saving...
                    </>
                  ) : (
                    "Save Changes"
                  )}
                </Button>
              </div>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
