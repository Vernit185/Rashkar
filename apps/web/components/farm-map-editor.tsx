"use client";

import React, { useEffect, useRef, useState, useCallback } from "react";
import L from "leaflet";
import {
  Layers,
  Locate,
  RotateCcw,
  Trash2,
  Compass,
  MapPin,
  Loader2,
  Info,
  Search,
  Plus,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import {
  calculateGeodesicAreaHectares,
  formatAreaPreview,
  MAHARASHTRA_VIEWPORT_CENTER,
  TALUKA_CENTERS,
} from "@/lib/geo-utils";
import { spatialApi } from "@/lib/api/client";
import type { AdminBoundarySearchResponse } from "@/lib/api/types";

export interface FarmMapEditorProps {
  initialPoints?: [number, number][];
  defaultTaluka?: string;
  captureMode?: "polygon" | "point";
  onModeChange?: (mode: "polygon" | "point") => void;
  onChange?: (points: [number, number][], areaPreview: { hectares: number; acres: number }) => void;
  height?: string;
  readOnly?: boolean;
}

type MapLayerType = "streets" | "topo";

export function FarmMapEditor({
  initialPoints = [],
  defaultTaluka,
  captureMode = "polygon",
  onModeChange,
  onChange,
  height = "h-[440px] sm:h-[500px]",
  readOnly = false,
}: FarmMapEditorProps) {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapInstanceRef = useRef<L.Map | null>(null);
  const tileLayerRef = useRef<L.TileLayer | null>(null);
  const markersRef = useRef<L.Marker[]>([]);
  const polylineRef = useRef<L.Polyline | null>(null);
  const polygonRef = useRef<L.Polygon | null>(null);

  const [points, setPoints] = useState<[number, number][]>(initialPoints);
  const [mapLayer, setMapLayer] = useState<MapLayerType>("streets");
  const [isLocating, setIsLocating] = useState(false);
  const [gpsStatus, setGpsStatus] = useState<string | null>(null);
  const [tileError, setTileError] = useState(false);

  // Manual WGS84 coordinate capture (usable completely offline without map tiles)
  const [manualLat, setManualLat] = useState("");
  const [manualLon, setManualLon] = useState("");
  const [coordError, setCoordError] = useState<string | null>(null);

  // Verified administrative boundary lookup search
  const [searchQuery, setSearchQuery] = useState("");
  const [searchingBoundary, setSearchingBoundary] = useState(false);
  const [boundarySearchResult, setBoundarySearchResult] = useState<AdminBoundarySearchResponse | null>(null);

  const areaPreview = formatAreaPreview(
    captureMode === "point" ? 0 : calculateGeodesicAreaHectares(points)
  );

  const defaultCenter: [number, number] =
    (defaultTaluka && TALUKA_CENTERS[defaultTaluka]) || MAHARASHTRA_VIEWPORT_CENTER;
  const initialCenter = initialPoints.length > 0 ? initialPoints[0] : defaultCenter;

  const captureModeRef = useRef(captureMode);
  captureModeRef.current = captureMode;

  const notifyChange = useCallback(
    (newPoints: [number, number][], modeOverride?: "polygon" | "point") => {
      const mode = modeOverride || captureModeRef.current;
      setPoints(newPoints);
      if (onChange) {
        const ha = mode === "point" ? 0 : calculateGeodesicAreaHectares(newPoints);
        onChange(newPoints, { hectares: ha, acres: ha * 2.47105 });
      }
    },
    [onChange]
  );

  const createVertexIcon = (index: number, isPointMode: boolean) => {
    return L.divIcon({
      className: "custom-farm-vertex",
      html: `
        <div style="
          width: 26px;
          height: 26px;
          border-radius: 9999px;
          background: #1b5e20;
          color: white;
          border: 2.5px solid white;
          box-shadow: 0 2px 6px rgba(0,0,0,0.4);
          display: flex;
          align-items: center;
          justify-content: center;
          font-size: 11px;
          font-weight: 800;
          cursor: grab;
        ">
          ${isPointMode ? "P" : index + 1}
        </div>
      `,
      iconSize: [26, 26],
      iconAnchor: [13, 13],
    });
  };

  // Free, open-source OSM / OpenTopoMap tile sources with explicit attribution (no paid API keys)
  const getTileUrl = useCallback((type: MapLayerType) => {
    if (type === "topo") {
      return {
        url: "https://tile.opentopomap.org/{z}/{x}/{y}.png",
        attribution:
          'Map data: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, SRTM | Map style: &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)',
      };
    }
    return {
      url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    };
  }, []);

  // Initialize Leaflet map
  useEffect(() => {
    if (!mapContainerRef.current || mapInstanceRef.current) return;

    const map = L.map(mapContainerRef.current, {
      center: initialCenter,
      zoom: initialPoints.length > 0 ? 16 : 7,
      zoomControl: false,
    });

    L.control.zoom({ position: "bottomright" }).addTo(map);

    const tileConfig = getTileUrl("streets");
    const tileLayer = L.tileLayer(tileConfig.url, {
      maxZoom: 19,
      attribution: tileConfig.attribution,
    }).addTo(map);

    tileLayer.on("tileerror", () => {
      setTileError(true);
    });

    tileLayerRef.current = tileLayer;
    mapInstanceRef.current = map;

    if (!readOnly) {
      map.on("click", (e: L.LeafletMouseEvent) => {
        const newCoord: [number, number] = [
          Number(e.latlng.lat.toFixed(7)),
          Number(e.latlng.lng.toFixed(7)),
        ];
        setPoints((prev) => {
          const updated = captureModeRef.current === "point" ? [newCoord] : [...prev, newCoord];
          if (onChange) {
            const ha =
              captureModeRef.current === "point" ? 0 : calculateGeodesicAreaHectares(updated);
            onChange(updated, { hectares: ha, acres: ha * 2.47105 });
          }
          return updated;
        });
      });
    }

    return () => {
      map.remove();
      mapInstanceRef.current = null;
    };
  }, [readOnly, getTileUrl, initialCenter, initialPoints.length, onChange]);

  // Switch tile layer
  useEffect(() => {
    if (!mapInstanceRef.current || !tileLayerRef.current) return;
    const map = mapInstanceRef.current;
    map.removeLayer(tileLayerRef.current);

    const tileConfig = getTileUrl(mapLayer);
    const newTileLayer = L.tileLayer(tileConfig.url, {
      maxZoom: 19,
      attribution: tileConfig.attribution,
    }).addTo(map);

    newTileLayer.on("tileerror", () => {
      setTileError(true);
    });
    tileLayerRef.current = newTileLayer;
  }, [mapLayer, getTileUrl]);

  // Sync markers and polygon/point overlay
  useEffect(() => {
    const map = mapInstanceRef.current;
    if (!map) return;

    markersRef.current.forEach((marker) => marker.remove());
    markersRef.current = [];

    if (polylineRef.current) {
      polylineRef.current.remove();
      polylineRef.current = null;
    }
    if (polygonRef.current) {
      polygonRef.current.remove();
      polygonRef.current = null;
    }

    if (points.length === 0) return;

    const isPointMode = captureMode === "point";
    points.forEach((point, idx) => {
      const marker = L.marker(point, {
        icon: createVertexIcon(idx, isPointMode),
        draggable: !readOnly,
      }).addTo(map);

      if (!readOnly) {
        marker.on("drag", (e: any) => {
          const newLatLng = e.target.getLatLng();
          setPoints((currentPoints) => {
            const next = [...currentPoints];
            next[idx] = [
              Number(newLatLng.lat.toFixed(7)),
              Number(newLatLng.lng.toFixed(7)),
            ];
            if (onChange) {
              const ha = isPointMode ? 0 : calculateGeodesicAreaHectares(next);
              onChange(next, { hectares: ha, acres: ha * 2.47105 });
            }
            return next;
          });
        });

        marker.bindTooltip(
          isPointMode ? "Farm Location Pin (drag to adjust)" : `Corner #${idx + 1} (drag to adjust)`,
          { direction: "top", offset: [0, -14] }
        );
      }

      markersRef.current.push(marker);
    });

    if (!isPointMode) {
      if (points.length >= 3) {
        polygonRef.current = L.polygon(points, {
          color: "#1b5e20",
          weight: 3,
          opacity: 0.9,
          fillColor: "#2e7d32",
          fillOpacity: 0.35,
        }).addTo(map);
      } else if (points.length === 2) {
        polylineRef.current = L.polyline(points, {
          color: "#1b5e20",
          weight: 3,
          opacity: 0.8,
          dashArray: "6, 8",
        }).addTo(map);
      }
    }
  }, [points, captureMode, readOnly, onChange]);

  // Fit bounds on initial points
  useEffect(() => {
    const map = mapInstanceRef.current;
    if (!map || points.length === 0) return;
    try {
      if (points.length >= 3) {
        map.fitBounds(L.latLngBounds(points), { padding: [45, 45], maxZoom: 18 });
      } else if (points.length === 1) {
        map.setView(points[0], 15);
      }
    } catch {
      // ignore invalid initial bounds
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Browser Geolocation capture with explicit permission & fallback handling
  const handleLocateGPS = () => {
    if (typeof navigator === "undefined" || !("geolocation" in navigator)) {
      setGpsStatus(
        "Geolocation is not supported in this browser. Enter WGS84 coordinates manually below or tap on the map."
      );
      return;
    }

    setIsLocating(true);
    setGpsStatus("Requesting browser GPS permission...");

    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setIsLocating(false);
        const lat = Number(pos.coords.latitude.toFixed(7));
        const lon = Number(pos.coords.longitude.toFixed(7));
        if (mapInstanceRef.current) {
          mapInstanceRef.current.flyTo([lat, lon], 17, { duration: 1.2 });
        }
        if (captureModeRef.current === "point" && !readOnly) {
          notifyChange([[lat, lon]], "point");
        }
        setManualLat(lat.toString());
        setManualLon(lon.toString());
        const acc = pos.coords.accuracy ? ` (±${Math.round(pos.coords.accuracy)}m)` : "";
        setGpsStatus(`GPS acquired: ${lat.toFixed(5)}°N, ${lon.toFixed(5)}°E${acc}`);
      },
      (err) => {
        setIsLocating(false);
        if (err.code === err.PERMISSION_DENIED) {
          setGpsStatus(
            "GPS permission denied. Use manual latitude/longitude entry below or click the map directly."
          );
        } else if (err.code === err.TIMEOUT) {
          setGpsStatus(
            "GPS request timed out. Move to an open sky area or enter coordinates manually below."
          );
        } else {
          setGpsStatus(
            "GPS signal unavailable on this device. Enter coordinates manually below or tap the map."
          );
        }
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
    );
  };

  // Manual WGS84 [latitude, longitude] entry usable without map tiles
  const handleAddManualCoord = () => {
    setCoordError(null);
    const lat = Number(manualLat);
    const lon = Number(manualLon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || manualLat.trim() === "" || manualLon.trim() === "") {
      setCoordError("Enter valid numeric WGS84 latitude and longitude values.");
      return;
    }
    if (lat < -90 || lat > 90) {
      setCoordError("Latitude must be in [-90, 90] (WGS84 / EPSG:4326).");
      return;
    }
    if (lon < -180 || lon > 180) {
      setCoordError("Longitude must be in [-180, 180] (WGS84 / EPSG:4326).");
      return;
    }

    const pt: [number, number] = [Number(lat.toFixed(7)), Number(lon.toFixed(7))];
    if (mapInstanceRef.current) {
      mapInstanceRef.current.flyTo(pt, 16, { duration: 1.0 });
    }
    if (captureMode === "point") {
      notifyChange([pt], "point");
    } else {
      notifyChange([...points, pt], "polygon");
    }
  };

  const handleBoundarySearch = async () => {
    if (!searchQuery.trim()) return;
    setSearchingBoundary(true);
    try {
      const res = await spatialApi.searchBoundaries(searchQuery.trim());
      setBoundarySearchResult(res);
    } catch {
      setBoundarySearchResult({
        has_verified_coverage: false,
        results: [],
        message: "Verified boundary search unavailable. Enter coordinates or pick directly on the map.",
      });
    } finally {
      setSearchingBoundary(false);
    }
  };

  const handleUndo = () => {
    if (points.length === 0) return;
    notifyChange(points.slice(0, -1));
  };

  const handleClear = () => {
    if (points.length >= 3 && !window.confirm("Clear the current farm geometry?")) {
      return;
    }
    notifyChange([]);
  };

  return (
    <div className="relative flex flex-col overflow-hidden rounded-2xl border border-line bg-canvas shadow-sm">
      {/* ── Top Bar: Mode Switch, Status & GPS ── */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-white/95 px-4 py-3 backdrop-blur">
        <div className="flex items-center gap-2">
          <span className="grid size-8 place-items-center rounded-xl bg-forest/10 text-forest">
            <Compass size={17} />
          </span>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold text-ink">
                {captureMode === "point"
                  ? points.length > 0
                    ? "Farm Location Pin Placed"
                    : "Tap map or enter GPS coordinates"
                  : points.length === 0
                  ? "Tap map to mark parcel corners"
                  : points.length < 3
                  ? `${points.length} corner${points.length > 1 ? "s" : ""} placed (need ${3 - points.length} more)`
                  : `Parcel Enclosed (${points.length} corners)`}
              </span>
              <Badge
                variant={
                  (captureMode === "point" && points.length === 1) ||
                  (captureMode === "polygon" && points.length >= 3)
                    ? "default"
                    : "outline"
                }
                className={
                  (captureMode === "point" && points.length === 1) ||
                  (captureMode === "polygon" && points.length >= 3)
                    ? "bg-leaf text-white border-0"
                    : ""
                }
              >
                {captureMode === "point" ? (points.length === 1 ? "Point Ready" : "Point Mode") : `${points.length} corners`}
              </Badge>
            </div>
            <p className="text-[11px] text-muted">
              {captureMode === "polygon" && points.length >= 3 ? (
                <>
                  Live WGS84 preview: <strong className="text-ink">{areaPreview.summary}</strong>
                </>
              ) : captureMode === "point" && points.length === 1 ? (
                <span className="font-mono">
                  {points[0][0].toFixed(5)}°N, {points[0][1].toFixed(5)}°E (EPSG:4326)
                </span>
              ) : (
                "Supports open-source map drawing and offline coordinate input"
              )}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {!readOnly && onModeChange && (
            <div className="flex rounded-lg border border-line bg-canvas p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => {
                  onModeChange("polygon");
                  notifyChange(points, "polygon");
                }}
                className={`rounded-md px-2 py-1 font-semibold transition ${
                  captureMode === "polygon" ? "bg-forest text-white" : "text-muted hover:text-ink"
                }`}
              >
                Polygon
              </button>
              <button
                type="button"
                onClick={() => {
                  onModeChange("point");
                  notifyChange(points.slice(0, 1), "point");
                }}
                className={`rounded-md px-2 py-1 font-semibold transition ${
                  captureMode === "point" ? "bg-forest text-white" : "text-muted hover:text-ink"
                }`}
              >
                Point Pin
              </button>
            </div>
          )}

          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 gap-1.5 text-xs"
            onClick={() => setMapLayer(mapLayer === "streets" ? "topo" : "streets")}
            title="Switch between OpenStreetMap Streets and OpenTopoMap"
          >
            <Layers size={14} className="text-leaf" />
            <span>{mapLayer === "streets" ? "OSM Street" : "OpenTopo"}</span>
          </Button>

          {!readOnly && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={handleLocateGPS}
              disabled={isLocating}
              title="Use Browser GPS"
            >
              {isLocating ? (
                <Loader2 size={14} className="animate-spin text-leaf" />
              ) : (
                <Locate size={14} className="text-leaf" />
              )}
              <span>Use GPS</span>
            </Button>
          )}
        </div>
      </div>

      {/* GPS Status Banner */}
      {gpsStatus && (
        <div className="flex items-center gap-2 bg-amber-50 px-4 py-2 text-xs text-amber-900 border-b border-amber-200">
          <Info size={14} className="shrink-0 text-amber-600" />
          <span>{gpsStatus}</span>
        </div>
      )}

      {/* Tile Fallback Banner */}
      {tileError && (
        <div className="flex items-center gap-2 bg-sky-50 px-4 py-1.5 text-[11px] text-sky-900 border-b border-sky-200">
          <Info size={13} className="shrink-0 text-sky-600" />
          <span>
            Map tiles could not load (offline or rate-limited). Coordinate capture below works without map tiles.
          </span>
        </div>
      )}

      {/* Verified Administrative Boundary Search */}
      {!readOnly && (
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-white px-4 py-2 text-xs">
          <Search size={14} className="text-muted shrink-0" />
          <Input
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search verified Maharashtra village / taluka / district..."
            className="h-8 flex-1 min-w-[200px] text-xs"
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 text-xs"
            onClick={handleBoundarySearch}
            disabled={searchingBoundary}
          >
            {searchingBoundary ? "Searching..." : "Search"}
          </Button>
          {boundarySearchResult && (
            <div className="w-full text-[11px] text-muted pt-1">
              {!boundarySearchResult.has_verified_coverage ? (
                <span className="text-amber-800">
                  {boundarySearchResult.message ||
                    "Verified statewide administrative boundary layer not loaded; enter coordinates or draw directly."}
                </span>
              ) : boundarySearchResult.results.length === 0 ? (
                <span>No matching verified boundary records found.</span>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {boundarySearchResult.results.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        if (mapInstanceRef.current) {
                          mapInstanceRef.current.flyTo(
                            [item.centroid.latitude, item.centroid.longitude],
                            14,
                            { duration: 1.0 }
                          );
                        }
                      }}
                      className="rounded-lg border border-line bg-canvas px-2 py-1 text-[11px] font-medium text-ink hover:border-leaf"
                    >
                      <MapPin size={11} className="inline mr-1 text-leaf" />
                      {[item.village, item.taluka, item.district].filter(Boolean).join(", ")}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ── Interactive Leaflet Map ── */}
      <div className={`relative w-full ${height} bg-[#142318]`}>
        <div ref={mapContainerRef} className="h-full w-full z-0" />

        {!readOnly && (
          <div className="absolute bottom-4 left-4 z-10 flex flex-wrap gap-2">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleUndo}
              disabled={points.length === 0}
              className="h-8 bg-white/95 text-xs text-ink shadow-md backdrop-blur hover:bg-white"
            >
              <RotateCcw size={14} /> Undo Point
            </Button>

            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleClear}
              disabled={points.length === 0}
              className="h-8 bg-white/95 text-xs text-red-700 shadow-md backdrop-blur hover:bg-red-50"
            >
              <Trash2 size={14} /> Clear
            </Button>
          </div>
        )}
      </div>

      {/* ── Offline-capable Manual Coordinate Entry (EPSG:4326) ── */}
      {!readOnly && (
        <div className="flex flex-wrap items-end gap-2 border-t border-line bg-white px-4 py-3 text-xs">
          <div>
            <label className="block text-[10px] font-bold uppercase text-muted mb-1">
              Latitude (°N, WGS84)
            </label>
            <Input
              type="number"
              step="any"
              value={manualLat}
              onChange={(e) => setManualLat(e.target.value)}
              placeholder="e.g. 19.9975"
              className="h-8 w-36 text-xs font-mono"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-muted mb-1">
              Longitude (°E, WGS84)
            </label>
            <Input
              type="number"
              step="any"
              value={manualLon}
              onChange={(e) => setManualLon(e.target.value)}
              placeholder="e.g. 73.7898"
              className="h-8 w-36 text-xs font-mono"
            />
          </div>
          <Button type="button" size="sm" variant="outline" className="h-8 text-xs" onClick={handleAddManualCoord}>
            <Plus size={14} className="mr-1" />
            {captureMode === "point" ? "Set Pin" : "Add Corner"}
          </Button>
          {coordError && <span className="text-[11px] text-red-700 font-medium">{coordError}</span>}
        </div>
      )}

      {/* ── Attribution & Coordinates Summary ── */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-canvas px-4 py-2 text-[11px] text-muted">
        <span>OpenStreetMap / OpenTopoMap open-source tiles • GeoJSON EPSG:4326 [lon, lat]</span>
        <span className="text-[10px] text-muted/80">Validated by PostGIS / PyProj on save</span>
      </div>
    </div>
  );
}

export default FarmMapEditor;
