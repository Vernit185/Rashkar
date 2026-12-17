import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import type * as ClientModule from "../lib/api/client";
import type * as GeoUtilsModule from "../lib/geo-utils";

const clientMod: typeof ClientModule = await import(
  new URL("../lib/api/client.ts", import.meta.url).href
);
const geoUtilsMod: typeof GeoUtilsModule = await import(
  new URL("../lib/geo-utils.ts", import.meta.url).href
);

const { farmsApi, spatialApi } = clientMod;
const {
  MAHARASHTRA_AGRO_CLIMATIC_ZONES,
  latLngToGeoJSONPoint,
  latLngsToGeoJSONPolygon,
  geoJSONGeometryToLatLngs,
  validateFarmPolygon,
} = geoUtilsMod;

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.resolve(__dirname, "..");

type FetchCall = { url: string; init?: RequestInit };

function withMockFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>
): { calls: FetchCall[]; restore: () => void } {
  const originalFetch = globalThis.fetch;
  const calls: FetchCall[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    calls.push({ url, init });
    return handler(url, init);
  }) as typeof fetch;

  return {
    calls,
    restore: () => {
      globalThis.fetch = originalFetch;
    },
  };
}

test("Canonical 9 Maharashtra Agro-Climatic Zones match specification", () => {
  const codes = MAHARASHTRA_AGRO_CLIMATIC_ZONES.map((z) => z.code);
  assert.deepEqual(codes, ["VRL", "VRN", "GH", "TR1", "TR2", "SC", "AR", "MR", "HRM"]);
});

test("geo-utils preserves [longitude, latitude] order for Point, Polygon, and MultiPolygon", () => {
  const pt = latLngToGeoJSONPoint(19.9975, 73.7898);
  assert.equal(pt.type, "Point");
  assert.deepEqual(pt.coordinates, [73.7898, 19.9975]);

  assert.throws(() => latLngToGeoJSONPoint(95.0, 73.7898), /Latitude/);
  assert.throws(() => latLngToGeoJSONPoint(19.9975, 450000), /Longitude/);

  const poly = latLngsToGeoJSONPolygon([
    [18.15, 74.5],
    [18.15, 74.52],
    [18.17, 74.52],
  ]);
  assert.equal(poly.type, "Polygon");
  assert.equal(poly.coordinates[0].length, 4);
  assert.deepEqual(poly.coordinates[0][0], [74.5, 18.15]);
  assert.deepEqual(poly.coordinates[0][3], [74.5, 18.15]);

  const extractedPt = geoJSONGeometryToLatLngs(pt);
  assert.deepEqual(extractedPt, [[19.9975, 73.7898]]);

  const extractedMulti = geoJSONGeometryToLatLngs({
    type: "MultiPolygon",
    coordinates: [poly.coordinates],
  });
  assert.equal(extractedMulti.length, 3);

  const bad = validateFarmPolygon([
    [18.15, 74.5],
    [18.15, 74.52],
  ]);
  assert.equal(bad.isValid, false);
});

test("farmsApi.create and spatialApi send exact Phase 1 contracts", async () => {
  const mock = withMockFetch(() =>
    new Response(
      JSON.stringify({
        id: "11111111-1111-1111-1111-111111111111",
        name: "Nashik Plot",
        geometry_type: "Point",
        declared_area_acres: 2.5,
      }),
      { status: 201, headers: { "Content-Type": "application/json" } }
    )
  );
  try {
    await farmsApi.create({
      name: "Nashik Plot",
      district: "Nashik",
      taluka: "Niphad",
      geometry: { type: "Point", coordinates: [74.11, 20.07] },
      declared_area_acres: 2.5,
    });
    assert.equal(mock.calls[0].init?.method, "POST");
    const body = JSON.parse(String(mock.calls[0].init?.body));
    assert.equal(body.geometry.type, "Point");
    assert.deepEqual(body.geometry.coordinates, [74.11, 20.07]);
    assert.equal(body.declared_area_acres, 2.5);

    await spatialApi.getFarmAnalysis("11111111-1111-1111-1111-111111111111");
    assert.ok(mock.calls[1].url.endsWith("/api/v1/spatial/farms/11111111-1111-1111-1111-111111111111?include_live_raster=false"));

    await spatialApi.searchBoundaries("Niphad");
    assert.ok(mock.calls[2].url.includes("/api/v1/spatial/boundaries/search?q=Niphad"));
  } finally {
    mock.restore();
  }
});

test("Farm map editor & location workflows contain no MapTiler keys and support GPS/manual/Point/spatial UI", () => {
  const editorSrc = fs.readFileSync(path.join(WEB_ROOT, "components/farm-map-editor.tsx"), "utf8");
  const wizardSrc = fs.readFileSync(path.join(WEB_ROOT, "components/guided-workflows.tsx"), "utf8");
  const detailSrc = fs.readFileSync(path.join(WEB_ROOT, "app/(app)/farms/[farmId]/page.tsx"), "utf8");

  assert.equal(editorSrc.includes("MAPTILER"), false);
  assert.equal(editorSrc.includes("maptiler.com"), false);
  assert.ok(editorSrc.includes("tile.openstreetmap.org"));
  assert.ok(editorSrc.includes("PERMISSION_DENIED"));
  assert.ok(editorSrc.includes("manualLat"));
  assert.ok(editorSrc.includes("captureMode"));

  assert.ok(wizardSrc.includes("declaredAreaAcres"));
  assert.ok(wizardSrc.includes("latLngToGeoJSONPoint"));

  assert.ok(detailSrc.includes("Maharashtra Agro-Climatic Zone Coverage"));
  assert.ok(detailSrc.includes("spatialApi.getFarmAnalysis"));
});
