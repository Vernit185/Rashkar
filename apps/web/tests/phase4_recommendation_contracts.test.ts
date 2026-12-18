import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import type * as ClientModule from "../lib/api/client";

const clientMod: typeof ClientModule = await import(
  new URL("../lib/api/client.ts", import.meta.url).href
);
const { recommendationsApi } = clientMod;

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.resolve(__dirname, "..");

test("recommendationsApi hits authoritative Phase 4 endpoints and sends structured payloads", async () => {
  const originalFetch = globalThis.fetch;
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: typeof input === "string" ? input : input.toString(), init });
    return new Response(
      JSON.stringify({
        run_id: "rec_abc123",
        engine_version: "cropnet-deterministic-v4.0.0",
        ranked_recommendations: [],
        hard_excluded_candidates: [],
        insufficient_evidence_candidates: [],
        required_farmer_inputs: [],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  }) as typeof fetch;

  try {
    await recommendationsApi.evaluateFarm("farm-1", {
      farm_id: "farm-1",
      manual_season_code: "rabi",
      target_crops: ["chickpea"],
    });
    assert.match(calls[0].url, /\/api\/v1\/recommendations\/farms\/farm-1\/evaluate$/);
    assert.equal(calls[0].init?.method, "POST");
    assert.deepEqual(JSON.parse(String(calls[0].init?.body)), {
      farm_id: "farm-1",
      manual_season_code: "rabi",
      target_crops: ["chickpea"],
    });

    await recommendationsApi.getRun("rec_abc123");
    assert.match(calls[1].url, /\/api\/v1\/recommendations\/runs\/rec_abc123$/);

    await recommendationsApi.getFarmHistory("farm-1", 10);
    assert.match(calls[2].url, /\/api\/v1\/recommendations\/farms\/farm-1\/history\?limit=10$/);

    await recommendationsApi.getFarmCoverage("farm-1", "rabi");
    assert.match(calls[3].url, /\/api\/v1\/recommendations\/farms\/farm-1\/coverage\?season_code=rabi$/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("advisory page wires recommendationsApi and renders withheld insufficient_evidence crops separately", () => {
  const src = fs.readFileSync(path.join(WEB_ROOT, "app/(app)/advisory/page.tsx"), "utf-8");
  assert.match(src, /recommendationsApi/);
  assert.match(src, /insufficient_evidence_candidates/);
  assert.match(src, /hard_excluded_candidates/);
  assert.match(src, /required_farmer_inputs/);
});
