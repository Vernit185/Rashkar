"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  Camera,
  Check,
  FileImage,
  Loader2,
  LocateFixed,
  Map,
  MapPin,
  RotateCcw,
  Search,
  Upload,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { farmsApi } from "@/lib/api/client";
import { useFarm } from "@/lib/farm-context";
import type { GeoJSONGeometry } from "@/lib/api/types";
import { FarmMap } from "@/components/dynamic-farm-map";
import {
  latLngToGeoJSONPoint,
  latLngsToGeoJSONPolygon,
  validateFarmPolygon,
  calculateGeodesicAreaHectares,
} from "@/lib/geo-utils";

export function FarmSetupForm() {
  const router = useRouter();
  const { refreshFarms, setSelectedFarmId } = useFarm();

  const [step, setStep] = useState(1);
  const [name, setName] = useState("");
  const [district, setDistrict] = useState("");
  const [taluka, setTaluka] = useState("");
  const [village, setVillage] = useState("");
  const [irrigationType, setIrrigationType] = useState("irrigated");
  const [waterSource, setWaterSource] = useState("canal");
  const [captureMode, setCaptureMode] = useState<"polygon" | "point">("polygon");
  const [declaredAreaAcres, setDeclaredAreaAcres] = useState("");

  // Real interactive polygon corners or point coordinate: [latitude, longitude][]
  const [boundaryPoints, setBoundaryPoints] = useState<[number, number][]>([]);
  const [areaPreview, setAreaPreview] = useState<{ hectares: number; acres: number }>({
    hectares: 0,
    acres: 0,
  });

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleBoundaryChange = (
    pts: [number, number][],
    preview: { hectares: number; acres: number }
  ) => {
    setBoundaryPoints(pts);
    setAreaPreview(preview);
    if (error && ((captureMode === "point" && pts.length === 1) || (captureMode === "polygon" && pts.length >= 3))) {
      setError(null);
    }
  };

  const handleProceedToStep2 = () => {
    if (!name.trim()) {
      setError("Please provide a name for this farm parcel.");
      return;
    }
    setError(null);
    setStep(2);
  };

  const handleProceedToStep3 = () => {
    if (captureMode === "point") {
      if (boundaryPoints.length < 1) {
        setError("Place a farm pin on the map, capture GPS, or enter latitude/longitude manually.");
        return;
      }
    } else {
      const validation = validateFarmPolygon(boundaryPoints);
      if (!validation.isValid) {
        setError(validation.error || "Please mark at least 3 corners on the map to form a closed boundary.");
        return;
      }
    }
    setError(null);
    setStep(3);
  };

  const handleSaveFarm = async () => {
    if (!name.trim()) {
      setError("Please provide a name for this farm parcel.");
      setStep(1);
      return;
    }

    let geometry: GeoJSONGeometry;
    if (captureMode === "point") {
      if (boundaryPoints.length < 1) {
        setError("Please place a Point pin or enter valid WGS84 coordinates.");
        setStep(2);
        return;
      }
      geometry = latLngToGeoJSONPoint(boundaryPoints[0][0], boundaryPoints[0][1]);
    } else {
      const validation = validateFarmPolygon(boundaryPoints);
      if (!validation.isValid) {
        setError(validation.error || "Please draw a valid farm boundary polygon.");
        setStep(2);
        return;
      }
      geometry = latLngsToGeoJSONPolygon(boundaryPoints);
    }

    const parsedDeclaredAcres = declaredAreaAcres.trim() ? Number(declaredAreaAcres) : undefined;
    if (parsedDeclaredAcres !== undefined && (!Number.isFinite(parsedDeclaredAcres) || parsedDeclaredAcres <= 0)) {
      setError("Declared farm area must be a positive number in acres.");
      setStep(2);
      return;
    }

    try {
      setIsSubmitting(true);
      setError(null);

      const newFarm = await farmsApi.create({
        name: name.trim(),
        taluka: taluka.trim() || undefined,
        village: village.trim() || undefined,
        district: district.trim() || undefined,
        state: "Maharashtra",
        irrigation_type: irrigationType,
        water_source: waterSource,
        geometry,
        declared_area_acres: parsedDeclaredAcres,
      });

      await refreshFarms();
      setSelectedFarmId(newFarm.id);
      router.push(`/farms/${newFarm.id}`);
    } catch (err: any) {
      setError(err?.message || "Failed to create farm. Please verify polygon boundary.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Card>
      <CardContent className="p-0">
        <div className="border-b border-line p-5 sm:p-6">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-sm font-extrabold text-ink">Farm registration wizard</p>
              <p className="text-xs text-muted mt-0.5">
                {step === 1 && "Step 1: Parcel details & agro-climatic region"}
                {step === 2 && "Step 2: Draw boundary on satellite map"}
                {step === 3 && "Step 3: Review & confirm registration"}
              </p>
            </div>
            <Badge>Step {step} of 3</Badge>
          </div>
          <div className="mt-4 h-2 overflow-hidden rounded-full bg-[#e7eee8]">
            <div
              className="h-full rounded-full bg-leaf transition-all duration-300"
              style={{ width: `${step * 33.333}%` }}
            />
          </div>
        </div>

        {error && (
          <div className="m-5 sm:m-6 flex items-start gap-3 rounded-xl bg-red-50 p-4 text-xs text-red-800 border border-red-200">
            <AlertCircle size={17} className="shrink-0 text-red-600" />
            <div>
              <p className="font-bold">Error</p>
              <p className="mt-0.5">{error}</p>
            </div>
          </div>
        )}

        <div className="p-5 sm:p-6">
          {/* ── STEP 1: General Details ── */}
          {step === 1 && (
            <div className="space-y-5">
              <label className="block">
                <span className="mb-2 block text-sm font-extrabold text-ink">
                  Farm Name <span className="text-red-500">*</span>
                </span>
                <Input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. North Orchard, Gat No 142"
                  required
                />
              </label>

              <div className="grid gap-4 sm:grid-cols-3">
                <label className="block">
                  <span className="mb-2 block text-sm font-extrabold text-ink">
                    District (Maharashtra)
                  </span>
                  <Input
                    value={district}
                    onChange={(e) => setDistrict(e.target.value)}
                    placeholder="e.g. Nashik, Pune, Nagpur"
                  />
                </label>

                <label className="block">
                  <span className="mb-2 block text-sm font-extrabold text-ink">
                    Taluka / Tehsil
                  </span>
                  <Input
                    value={taluka}
                    onChange={(e) => setTaluka(e.target.value)}
                    placeholder="e.g. Niphad, Baramati, Hingna"
                  />
                </label>

                <label className="block">
                  <span className="mb-2 block text-sm font-extrabold text-ink">
                    Village / Locality (Optional)
                  </span>
                  <Input
                    value={village}
                    onChange={(e) => setVillage(e.target.value)}
                    placeholder="e.g. Pimpalgaon, Malegaon"
                  />
                </label>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-2 block text-sm font-extrabold text-ink">
                    Irrigation Type
                  </span>
                  <Select value={irrigationType} onValueChange={setIrrigationType}>
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="irrigated">Perennial Irrigated (Drip / Furrow)</SelectItem>
                      <SelectItem value="mixed">Mixed (Protective / Seasonal)</SelectItem>
                      <SelectItem value="rainfed">Pure Rainfed (Dryland Kharif)</SelectItem>
                    </SelectContent>
                  </Select>
                </label>

                <label className="block">
                  <span className="mb-2 block text-sm font-extrabold text-ink">
                    Primary Water Source
                  </span>
                  <Select value={waterSource} onValueChange={setWaterSource}>
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="canal">Canal (Nira / Mutha)</SelectItem>
                      <SelectItem value="well">Open Dug Well</SelectItem>
                      <SelectItem value="borewell">Deep Borewell</SelectItem>
                      <SelectItem value="river">River Lift Irrigation</SelectItem>
                      <SelectItem value="farm_pond">Farm Pond (Shet-tale)</SelectItem>
                      <SelectItem value="rainfall">Direct Rainfall only</SelectItem>
                    </SelectContent>
                  </Select>
                </label>
              </div>
            </div>
          )}

          {/* ── STEP 2: Real Interactive Map Boundary Drawing ── */}
          {step === 2 && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-extrabold text-ink">Capture Farm Location (Polygon or Point)</p>
                  <p className="text-xs text-muted">
                    Draw field boundary corners or switch to Point Pin mode for GPS-only registration.
                  </p>
                </div>
                <div>
                  {captureMode === "point" ? (
                    <Badge className={boundaryPoints.length === 1 ? "bg-leaf text-white border-0 text-xs" : ""} variant={boundaryPoints.length === 1 ? "default" : "outline"}>
                      {boundaryPoints.length === 1 ? "Point pin placed" : "Place 1 point pin"}
                    </Badge>
                  ) : boundaryPoints.length < 3 ? (
                    <Badge variant="outline" className="border-amber-300 bg-amber-50 text-amber-800 text-xs">
                      {3 - boundaryPoints.length} more corner{3 - boundaryPoints.length > 1 ? "s" : ""} required
                    </Badge>
                  ) : (
                    <Badge className="bg-leaf text-white border-0 text-xs">
                      {boundaryPoints.length} corners • {areaPreview.hectares.toFixed(2)} ha ({areaPreview.acres.toFixed(2)} ac)
                    </Badge>
                  )}
                </div>
              </div>

              {/* Interactive Open-Source Leaflet Map */}
              <FarmMap
                initialPoints={boundaryPoints}
                defaultTaluka={taluka || undefined}
                captureMode={captureMode}
                onModeChange={setCaptureMode}
                onChange={handleBoundaryChange}
                height="h-[400px] sm:h-[460px]"
              />

              <div className="rounded-xl border border-line bg-white p-3.5 text-xs">
                <label className="block">
                  <span className="font-bold text-ink">
                    {captureMode === "point"
                      ? "Farmer-Declared Area (Acres, Recommended for Point Farms)"
                      : "Farmer-Declared Area Override Note (Acres, Optional)"}
                  </span>
                  <span className="block text-[11px] text-muted mt-0.5 mb-2">
                    Kept separately from geometry-calculated geodesic area; never alters your drawn polygon.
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

              <div className="rounded-xl border border-line bg-canvas p-3.5 text-xs text-muted flex items-start gap-2.5">
                <MapPin size={16} className="text-leaf shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <p className="font-semibold text-ink">How to draw your farm parcel:</p>
                  <p className="text-[11px] leading-relaxed">
                    1. Switch between <strong>Satellite</strong> and <strong>Street</strong> views or tap <strong>GPS</strong> to locate your field.
                    <br />
                    2. Click each corner of the farm. A minimum of 3 corners forms a closed parcel.
                    <br />
                    3. Drag any numbered pin to fine-tune the boundary along bunds or trees.
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* ── STEP 3: Review & Confirmation ── */}
          {step === 3 && (
            <div className="space-y-5">
              <div className="rounded-2xl border border-line bg-canvas p-5">
                <div className="flex items-center gap-3">
                  <span className="grid size-10 place-items-center rounded-xl bg-[#e8f5e9] text-leaf">
                    <Check size={19} />
                  </span>
                  <div>
                    <p className="text-sm font-extrabold text-ink">Ready to save {name || "your farm"}</p>
                    <p className="text-xs text-muted">
                      Your parcel geometry will be validated and registered in the agricultural database.
                    </p>
                  </div>
                </div>

                <div className="mt-5 grid grid-cols-2 gap-3 text-xs pt-4 border-t border-line sm:grid-cols-4">
                  <div>
                    <span className="text-muted block text-[10px]">Taluka / District</span>
                    <span className="font-bold text-ink">
                      {[taluka, district].filter(Boolean).join(", ") || "Pending spatial resolution"}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted block text-[10px]">Village</span>
                    <span className="font-bold text-ink">{village || "Not specified"}</span>
                  </div>
                  <div>
                    <span className="text-muted block text-[10px]">Irrigation Type</span>
                    <span className="font-bold text-ink capitalize">{irrigationType}</span>
                  </div>
                  <div>
                    <span className="text-muted block text-[10px]">Water Source</span>
                    <span className="font-bold text-ink capitalize">{waterSource}</span>
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-2 gap-3 text-xs pt-3 border-t border-line bg-white/80 p-3 rounded-xl border border-line">
                  <div>
                    <span className="text-muted block text-[10px]">Geometry Mode</span>
                    <span className="font-bold text-ink">
                      {captureMode === "point"
                        ? "Point Pin (EPSG:4326)"
                        : `Polygon (${boundaryPoints.length} corners)`}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted block text-[10px]">Area Provenance Preview</span>
                    <span className="font-bold text-leaf">
                      {captureMode === "polygon"
                        ? `${areaPreview.hectares.toFixed(2)} ha (${areaPreview.acres.toFixed(2)} ac) calculated`
                        : declaredAreaAcres
                        ? `${Number(declaredAreaAcres).toFixed(2)} acres farmer-declared`
                        : "Area unspecified"}
                    </span>
                  </div>
                </div>

                <p className="mt-2 text-[10px] text-muted italic">
                  * Authoritative WGS84 geodesic area, PostGIS boundary lookup, and agro-climatic zone intersections are evaluated upon registration.
                </p>
              </div>

              {/* Boundary Map Confirmation Preview */}
              <div className="space-y-2">
                <p className="text-xs font-bold text-ink">Mapped Geometry Preview</p>
                <FarmMap
                  initialPoints={boundaryPoints}
                  defaultTaluka={taluka || undefined}
                  captureMode={captureMode}
                  readOnly={true}
                  height="h-[260px]"
                />
              </div>
            </div>
          )}

          {/* ── Action Buttons ── */}
          <div className="mt-6 flex gap-3">
            {step > 1 && (
              <Button
                variant="secondary"
                onClick={() => {
                  setError(null);
                  setStep((value) => value - 1);
                }}
                disabled={isSubmitting}
              >
                Back
              </Button>
            )}
            {step === 1 && (
              <Button onClick={handleProceedToStep2}>
                Continue to Boundary Map
              </Button>
            )}
            {step === 2 && (
              <Button
                onClick={handleProceedToStep3}
                disabled={boundaryPoints.length < 3}
                className="bg-forest hover:bg-forest/90"
              >
                Review & Confirm Boundary
              </Button>
            )}
            {step === 3 && (
              <Button
                onClick={handleSaveFarm}
                disabled={isSubmitting}
                className="bg-forest hover:bg-forest/90"
              >
                {isSubmitting ? (
                  <>
                    <Loader2 size={16} className="animate-spin" /> Registering Farm...
                  </>
                ) : (
                  "Confirm & Save Farm"
                )}
              </Button>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export function UploadWorkflow({
  kind = "crop image",
  accept = "image/*",
  onUpload,
}: {
  kind?: string;
  accept?: string;
  onUpload?: (file: File) => Promise<void>;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadSuccess, setUploadSuccess] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0];
    if (selected) {
      setFile(selected);
      setUploadSuccess(false);
      setUploadError(null);
    }
  };

  const handleUploadClick = async () => {
    if (!file || !onUpload) return;
    try {
      setUploading(true);
      setUploadError(null);
      await onUpload(file);
      setUploadSuccess(true);
    } catch (err: any) {
      setUploadError(err?.message || "Failed to process uploaded file.");
    } finally {
      setUploading(false);
    }
  };

  return (
    <Card className="overflow-hidden border-0 bg-[#153c2b] text-white">
      <CardContent className="grid gap-6 p-6 sm:p-8 lg:grid-cols-[1fr_.75fr]">
        <div>
          <Badge className="bg-white/12 text-white">Guided upload</Badge>
          <h2 className="mt-4 text-2xl font-extrabold tracking-[-0.04em]">
            {file ? "File ready for analysis" : `Add a clear ${kind}`}
          </h2>
          <p className="mt-3 max-w-lg text-sm leading-6 text-white/70">
            {file
              ? `${file.name} (${(file.size / 1024).toFixed(0)} KB) selected.`
              : `Use a clear, high-resolution document or photograph. CropNet will process it against verified agronomic rules.`}
          </p>

          {uploadError && (
            <div className="mt-3 rounded-lg bg-red-900/50 p-3 text-xs text-red-200 border border-red-700/60">
              {uploadError}
            </div>
          )}

          <input
            ref={inputRef}
            type="file"
            accept={accept}
            className="hidden"
            onChange={handleFileChange}
          />

          <div className="mt-6 flex flex-wrap gap-3">
            <Button
              className="bg-white text-forest hover:bg-white/90"
              onClick={() => inputRef.current?.click()}
              disabled={uploading}
            >
              <Camera size={18} /> {file ? "Change file" : "Select file / Camera"}
            </Button>

            {file && onUpload && (
              <Button
                className="bg-leaf hover:bg-leaf/90 text-white"
                onClick={handleUploadClick}
                disabled={uploading}
              >
                {uploading ? (
                  <>
                    <Loader2 size={16} className="animate-spin" /> Processing...
                  </>
                ) : (
                  <>
                    <Upload size={16} /> Run Analysis
                  </>
                )}
              </Button>
            )}

            {file && !uploading && (
              <Button
                variant="ghost"
                className="text-white hover:bg-white/10"
                onClick={() => setFile(null)}
              >
                <RotateCcw size={17} /> Clear
              </Button>
            )}
          </div>
        </div>

        <div className="grid min-h-52 place-items-center rounded-2xl border border-white/15 bg-white/6 p-4">
          <div className="text-center">
            {uploadSuccess ? (
              <Check className="mx-auto text-[#a5d6a7]" size={36} />
            ) : file ? (
              <FileImage className="mx-auto text-[#a5d6a7]" size={36} />
            ) : (
              <Upload className="mx-auto text-white/45" size={34} />
            )}
            <p className="mt-3 text-xs font-bold text-white/80">
              {uploadSuccess ? "Processing completed" : file ? file.name : "No file selected"}
            </p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export function SearchBox({
  placeholder,
  value,
  onChange,
}: {
  placeholder: string;
  value?: string;
  onChange?: (val: string) => void;
}) {
  const [internalQuery, setInternalQuery] = useState("");
  const query = value !== undefined ? value : internalQuery;

  const handleChange = (newVal: string) => {
    if (onChange) {
      onChange(newVal);
    } else {
      setInternalQuery(newVal);
    }
  };

  return (
    <div className="relative">
      <Search className="absolute top-1/2 left-4 -translate-y-1/2 text-muted" size={18} />
      <Input
        value={query}
        onChange={(event) => handleChange(event.target.value)}
        className="pl-11"
        placeholder={placeholder}
        aria-label={placeholder}
      />
    </div>
  );
}
