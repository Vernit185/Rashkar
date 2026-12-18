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

test("evidenceActivationApi wires admin source ingestion, preview, review, and readiness endpoints", async () => {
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
    await evidenceActivationApi.listSources();
    assert.match(calls[0].url, /\/api\/v1\/evidence-activation\/sources$/);

    await evidenceActivationApi.ingestSourceUrl("icar_kharif_agro_advisories_2025", {
      version_label: "2025-r1",
    });
    assert.match(
      calls[1].url,
      /\/api\/v1\/evidence-activation\/sources\/icar_kharif_agro_advisories_2025\/ingest-url$/
    );
    assert.equal(calls[1].init?.method, "POST");

    await evidenceActivationApi.previewDocument("doc-123", 2);
    assert.match(calls[2].url, /\/api\/v1\/evidence-activation\/documents\/doc-123\/preview\?page_number=2$/);

    await evidenceActivationApi.listCandidates({
      crop: "soybean",
      district: "Akola",
      review_status: "pending_review",
    });
    assert.match(
      calls[3].url,
      /\/api\/v1\/evidence-activation\/candidates\?crop=soybean&district=Akola&review_status=pending_review$/
    );

    await evidenceActivationApi.reviewCandidate("cand-9", {
      action: "approve",
      reason: "Verified against Table 1",
      evidence_tier: "tier_1",
    });
    assert.match(calls[4].url, /\/api\/v1\/evidence-activation\/candidates\/cand-9\/review$/);
    assert.equal(JSON.parse(String(calls[4].init?.body)).action, "approve");

    await evidenceActivationApi.getReadiness({ district: "Nagpur", target_year: 2025 });
    assert.match(
      calls[5].url,
      /\/api\/v1\/evidence-activation\/readiness\?district=Nagpur&target_year=2025$/
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("admin evidence review workspace renders preview, licence gates, review controls, and readiness distinction", () => {
  const src = fs.readFileSync(
    path.join(WEB_ROOT, "app/(app)/admin/evidence/page.tsx"),
    "utf-8"
  );
  assert.match(src, /evidenceActivationApi/);
  assert.match(src, /Document Preview Unavailable|preview_available/);
  assert.match(src, /licence_status|operational_licence_eligible/);
  assert.match(src, /passes_phase4_gate/);
  assert.match(src, /approve/);
  assert.match(src, /reject/);
  assert.match(src, /request_correction/);
});
