import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import type * as ClientModule from "../lib/api/client";

const clientMod: typeof ClientModule = await import(
  new URL("../lib/api/client.ts", import.meta.url).href
);
const { evidenceActivationApi } = clientMod;

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.resolve(__dirname, "..");

test("Phase 5B evidenceActivationApi wires Vidarbha batch run and category/language candidate filters", async () => {
  const originalFetch = globalThis.fetch;
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: typeof input === "string" ? input : input.toString(), init });
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;

  try {
    await evidenceActivationApi.listCandidates({
      crop: "cotton",
      evidence_category: "contingency_plan",
      language_code: "mr",
    });
    assert.match(
      calls[0].url,
      /\/api\/v1\/evidence-activation\/candidates\?crop=cotton&evidence_category=contingency_plan&language_code=mr$/
    );

    await evidenceActivationApi.runVidarbhaBatch({ resume_failed_only: true });
    assert.match(calls[1].url, /\/api\/v1\/evidence-activation\/vidarbha-batch\/run$/);
    assert.equal(calls[1].init?.method, "POST");
    assert.equal(JSON.parse(String(calls[1].init?.body)).resume_failed_only, true);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Admin Evidence page renders Vidarbha Batch 1 readiness, contingency isolation, language code, and taluka exceptions", () => {
  const src = fs.readFileSync(
    path.join(WEB_ROOT, "app/(app)/admin/evidence/page.tsx"),
    "utf-8"
  );
  assert.match(src, /runVidarbhaBatch/);
  assert.match(src, /contingency_plan/);
  assert.match(src, /vidarbha_batch1_cohort/);
  assert.match(src, /source_region_zone/);
  assert.match(src, /taluka_exceptions/);
  assert.match(src, /language_code/);
  assert.match(src, /last_ingestion_error/);
});
