"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  BookOpenText,
  CalendarDays,
  ClipboardCheck,
  Loader2,
  Search,
  Sprout,
} from "lucide-react";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cropsApi } from "@/lib/api/client";
import type {
  CropCatalogSummary,
  CropFullProfile,
  MaharashtraSeasonCalendar,
} from "@/lib/api/types";

export default function CropsPage() {
  const [crops, setCrops] = useState<CropCatalogSummary[]>([]);
  const [seasons, setSeasons] = useState<MaharashtraSeasonCalendar[]>([]);
  const [selectedProfile, setSelectedProfile] = useState<CropFullProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingProfile, setLoadingProfile] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function loadCatalogue() {
      try {
        setLoading(true);
        setError(null);
        const [cropsRes, seasonsRes] = await Promise.allSettled([
          cropsApi.list(),
          cropsApi.seasons(),
        ]);
        if (!active) return;

        if (cropsRes.status === "fulfilled") {
          setCrops(cropsRes.value);
        } else {
          setError("Unable to load verified crop catalogue from backend.");
        }
        if (seasonsRes.status === "fulfilled") {
          setSeasons(seasonsRes.value);
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    loadCatalogue();
    return () => {
      active = false;
    };
  }, []);

  const filteredCrops = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return crops;
    return crops.filter(
      (c) =>
        c.common_name.toLowerCase().includes(q) ||
        c.scientific_name.toLowerCase().includes(q) ||
        c.category.toLowerCase().includes(q) ||
        (c.marathi_name || "").toLowerCase().includes(q),
    );
  }, [crops, searchQuery]);

  const handleInspectCrop = async (cropId: string) => {
    try {
      setLoadingProfile(true);
      setError(null);
      const profile = await cropsApi.get(cropId);
      setSelectedProfile(profile);
    } catch (err: any) {
      setError(err?.message || "Failed to load crop profile details.");
    } finally {
      setLoadingProfile(false);
    }
  };

  return (
    <div className="space-y-7">
      <PageHeader
        eyebrow="Crop catalogue"
        title="Crop Intelligence Catalogue"
        description="Verified crop profiles, Maharashtra cropping calendars, and evidence-grounded soil, climate, and water requirements."
        backHref="/"
        actions={
          <Button asChild className="bg-forest">
            <Link href="/advisory">
              <ClipboardCheck size={16} /> Start Farm Advisory
            </Link>
          </Button>
        }
      />

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs text-red-800 flex items-center gap-2">
          <AlertCircle size={16} />
          <span>{error}</span>
        </div>
      )}

      {/* Search Bar */}
      <div className="relative max-w-md">
        <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
        <Input
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search registered crops by name, Marathi name, or category..."
          className="pl-9"
        />
      </div>

      {/* Maharashtra Seasons */}
      {seasons.length > 0 && (
        <Card>
          <CardContent className="p-6 space-y-4">
            <div className="flex items-center gap-2">
              <CalendarDays size={18} className="text-forest" />
              <h2 className="text-base font-extrabold text-ink">Maharashtra Cropping Seasons</h2>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              {seasons.map((s) => (
                <div key={s.season_name} className="rounded-2xl border border-line bg-canvas p-4 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-extrabold text-ink">{s.season_name}</span>
                    <Badge variant="outline" className="text-[10px]">{s.marathi_name}</Badge>
                  </div>
                  <p className="text-xs font-semibold text-forest">{s.period_months}</p>
                  <p className="text-xs text-muted">{s.description}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Registered Crops Catalogue */}
      {loading ? (
        <div className="py-16 text-center">
          <Loader2 size={28} className="mx-auto animate-spin text-leaf" />
          <p className="mt-3 text-xs text-muted">Loading registered crop profiles from backend...</p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {filteredCrops.map((crop) => (
            <Card key={crop.id} className="border-line hover:border-leaf/50 transition-all">
              <CardContent className="p-5 space-y-3 flex flex-col justify-between h-full">
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-base font-extrabold text-ink flex items-center gap-1.5">
                        <Sprout size={16} className="text-leaf" />
                        {crop.common_name}
                      </h3>
                      {crop.marathi_name && (
                        <span className="text-xs text-muted">{crop.marathi_name}</span>
                      )}
                    </div>
                    <Badge variant="outline" className="text-[10px]">{crop.category}</Badge>
                  </div>
                  <p className="text-[11px] italic text-muted">{crop.scientific_name}</p>
                  {crop.primary_source_org && (
                    <p className="text-[11px] text-muted">Source: {crop.primary_source_org}</p>
                  )}
                  {crop.degraded_mode && (
                    <Badge className="bg-amber-100 text-amber-900 border-0 text-[10px]">
                      Served from cached fallback
                    </Badge>
                  )}
                </div>

                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => handleInspectCrop(crop.id)}
                  className="w-full gap-1.5 text-xs font-bold"
                >
                  <BookOpenText size={14} /> View Verified Requirements
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Selected Crop Profile Detail Drawer/Card */}
      {loadingProfile && (
        <div className="py-8 text-center text-xs text-muted">
          <Loader2 size={20} className="mx-auto animate-spin mb-2" />
          Loading crop requirement tables...
        </div>
      )}

      {selectedProfile && !loadingProfile && (
        <Card className="border-forest/40 bg-[#f9fbf9]">
          <CardContent className="p-6 space-y-4">
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div>
                <h3 className="text-lg font-extrabold text-ink">
                  {selectedProfile.common_name} ({selectedProfile.scientific_name})
                </h3>
                <p className="text-xs text-muted">
                  Type: {selectedProfile.crop_type} · Source mode: {selectedProfile.data_source_mode || "database"}
                </p>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setSelectedProfile(null)}>
                Close
              </Button>
            </div>

            <div className="grid gap-4 sm:grid-cols-3 text-xs">
              {selectedProfile.soil && (
                <div className="rounded-xl border border-line bg-white p-4 space-y-1">
                  <strong className="text-ink block">Soil Requirements</strong>
                  <p className="text-muted">Min depth: {selectedProfile.soil.min_soil_depth_cm} cm</p>
                  <p className="text-muted">
                    Preferred: {selectedProfile.soil.preferred_textures.join(", ")}
                  </p>
                  <p className="text-muted">Salinity: {selectedProfile.soil.salinity_sensitivity}</p>
                </div>
              )}
              {selectedProfile.climate && (
                <div className="rounded-xl border border-line bg-white p-4 space-y-1">
                  <strong className="text-ink block">Climate Requirements</strong>
                  <p className="text-muted">
                    Optimum Temp: {selectedProfile.climate.temp_optimum_min_c}–{selectedProfile.climate.temp_optimum_max_c}°C
                  </p>
                  <p className="text-muted">
                    Rainfall: {selectedProfile.climate.annual_rainfall_min_mm ?? "Unverified"}–{selectedProfile.climate.annual_rainfall_max_mm ?? "Unverified"} mm
                  </p>
                  <p className="text-muted">Heat: {selectedProfile.climate.heat_sensitivity}</p>
                </div>
              )}
              {selectedProfile.water && (
                <div className="rounded-xl border border-line bg-white p-4 space-y-1">
                  <strong className="text-ink block">Water Requirements</strong>
                  <p className="text-muted">Rainfed suitable: {selectedProfile.water.rainfed_suitable ? "Yes" : "No"}</p>
                  <p className="text-muted">Dependency: {selectedProfile.water.irrigation_dependency}</p>
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
