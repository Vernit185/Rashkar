import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import type * as ClientModule from "../lib/api/client";

const clientMod: typeof ClientModule = await import(
  new URL("../lib/api/client.ts", import.meta.url).href
);
const { soilApi, advisoryApi, waterApi, cropsApi, weatherApi } = clientMod;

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

test("soilApi.analyse sends JSON body { depth, force_refresh } via POST", async () => {
  const mock = withMockFetch(() =>
    new Response(JSON.stringify({ availability_status: "available" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })
  );
  try {
    await soilApi.analyse("farm-abc", "0-15cm", true);
    assert.equal(mock.calls.length, 1);
    assert.match(mock.calls[0].url, /\/api\/v1\/farms\/farm-abc\/soil\/analyse$/);
    assert.equal(mock.calls[0].init?.method, "POST");
    const parsed = JSON.parse(String(mock.calls[0].init?.body));
    assert.deepEqual(parsed, { depth: "0-15cm", force_refresh: true });
  } finally {
    mock.restore();
  }
});

test("advisoryApi.evaluateFarm and processFollowup match backend Pydantic schemas", async () => {
  const mock = withMockFetch(() =>
    new Response(JSON.stringify({ decision_id: "dec_1", crop_outcomes: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })
  );
  try {
    await advisoryApi.evaluateFarm({
      farm_id: "farm-1",
      taluka: "Phaltan",
      district: "Satara",
      target_crops: ["pomegranate", "chickpea"],
      target_season: "rabi",
    });
    const evalBody = JSON.parse(String(mock.calls[0].init?.body));
    assert.deepEqual(evalBody.target_crops, ["pomegranate", "chickpea"]);
    assert.equal(evalBody.target_season, "rabi");
    assert.equal(evalBody.farm_id, "farm-1");

    await advisoryApi.processFollowup({
      decision_id: "dec_1",
      answers: { soil_depth_cm: "Deep (> 60 cm)" },
    });
    assert.match(mock.calls[1].url, /\/api\/v1\/agriculture\/follow-up$/);
    const fuBody = JSON.parse(String(mock.calls[1].init?.body));
    assert.equal(fuBody.decision_id, "dec_1");
    assert.equal(fuBody.answers.soil_depth_cm, "Deep (> 60 cm)");
  } finally {
    mock.restore();
  }
});

test("waterApi uses seasonal_availability and manual measurements endpoint", async () => {
  const mock = withMockFetch(() =>
    new Response(JSON.stringify({ id: "ws-1", measurements: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })
  );
  try {
    await waterApi.createSource("farm-1", {
      name: "East Well",
      source_type: "open_well",
      irrigation_method: "drip",
      seasonal_availability: "perennial",
    });
    const srcBody = JSON.parse(String(mock.calls[0].init?.body));
    assert.equal(srcBody.seasonal_availability, "perennial");
    assert.equal("seasonal_availability_days" in srcBody, false);

    await waterApi.addManualMeasurements("farm-1", "rep-1", [
      { parameter_key: "boron", original_value: 1.2, original_unit: "mg/L" },
    ]);
    assert.match(
      mock.calls[1].url,
      /\/api\/v1\/farms\/farm-1\/water\/reports\/rep-1\/measurements$/
    );
    const measBody = JSON.parse(String(mock.calls[1].init?.body));
    assert.equal(measBody.measurements[0].parameter_key, "boron");
    assert.equal(measBody.measurements[0].original_unit, "mg/L");
  } finally {
    mock.restore();
  }
});

test("cropsApi.list and cropsApi.seasons hit real backend endpoints", async () => {
  const mock = withMockFetch(() =>
    new Response(JSON.stringify([]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    })
  );
  try {
    await cropsApi.list("Cereal", "rabi");
    assert.match(mock.calls[0].url, /\/api\/v1\/crops\?category=Cereal&season=rabi$/);

    await cropsApi.seasons();
    assert.match(mock.calls[1].url, /\/api\/v1\/agriculture\/seasons$/);
  } finally {
    mock.restore();
  }
});

test("weatherApi surfaces explicit 503 unavailable error without faking data", async () => {
  const mock = withMockFetch(() =>
    new Response(
      JSON.stringify({
        detail: {
          availability_state: "PROVIDER_UNAVAILABLE",
          provider: "OpenWeather",
          message: "OpenWeather API unavailable",
        },
      }),
      { status: 503, headers: { "Content-Type": "application/json" } }
    )
  );
  try {
    await assert.rejects(
      () => weatherApi.getCurrent("farm-1"),
      (err: Error) => {
        assert.match(err.message, /OpenWeather|unavailable|503/i);
        return true;
      }
    );
  } finally {
    mock.restore();
  }
});

test("remediated pages wire backend contracts cleanly", () => {
  const advisorySrc = fs.readFileSync(
    path.join(WEB_ROOT, "app/(app)/advisory/page.tsx"),
    "utf-8"
  );
  assert.match(advisorySrc, /target_crops/);
  assert.match(advisorySrc, /target_season/);
  for (const state of [
    "VERIFIED_SUITABLE",
    "CONDITIONALLY_SUITABLE_PENDING_DATA",
    "REGIONAL_SCREENING_ONLY",
    "REQUIRES_REGIONAL_VALIDATION",
    "UNSUITABLE_VERIFIED_CONSTRAINT",
    "ABSTAIN_INSUFFICIENT_EVIDENCE",
  ]) {
    assert.ok(advisorySrc.includes(state), `Missing decision state ${state} in advisory page`);
  }

  const waterSrc = fs.readFileSync(
    path.join(WEB_ROOT, "app/(app)/farms/[farmId]/water/page.tsx"),
    "utf-8"
  );
  assert.match(waterSrc, /seasonal_availability/);
  assert.match(waterSrc, /manual_measurements|confirmReport/);

  const cropsSrc = fs.readFileSync(
    path.join(WEB_ROOT, "app/(app)/crops/page.tsx"),
    "utf-8"
  );
  assert.match(cropsSrc, /cropsApi/);

  const assistantSrc = fs.readFileSync(
    path.join(WEB_ROOT, "app/(app)/assistant/page.tsx"),
    "utf-8"
  );
  assert.match(assistantSrc, /advisoryApi/);
  assert.equal(assistantSrc.includes("Baramati Pilot"), false);
});
