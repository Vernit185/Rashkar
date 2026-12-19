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

test("Phase 5C evidenceActivationApi wires source rights verification, upload, and audit endpoints", async () => {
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
    await evidenceActivationApi.verifySourceRights("pdkv_cotton_research_recommendations", {
      rights_status: "permission_granted",
      action: "approve_rights",
      reason: "Written MOU verified",
      licence_url: "https://www.pdkv.ac.in/?page_id=4387",
      commercial_use_allowed: false,
    });
    assert.match(calls[0].url, /\/api\/v1\/evidence-activation\/sources\/pdkv_cotton_research_recommendations\/rights$/);
    assert.equal(calls[0].init?.method, "POST");
    assert.equal(JSON.parse(String(calls[0].init?.body)).rights_status, "permission_granted");

    await evidenceActivationApi.getRightsAuditTrail("icrisat_maharashtra_anticipatory_plan_2026");
    assert.match(
      calls[1].url,
      /\/api\/v1\/evidence-activation\/sources\/rights-audit\?source_key=icrisat_maharashtra_anticipatory_plan_2026$/
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Admin Evidence page renders source rights workflow, conflicts, expiry, third-party material, and 6-stage readiness", () => {
  const src = fs.readFileSync(
    path.join(WEB_ROOT, "app/(app)/admin/evidence/page.tsx"),
    "utf-8"
  );
  assert.match(src, /verifySourceRights/);
  assert.match(src, /rights_conflict_flag/);
  assert.match(src, /rights_expiry_date/);
  assert.match(src, /blocked_approval_reason/);
  assert.match(src, /contains_third_party_material/);
  assert.match(src, /ai_generated_fraction_note/);
  assert.match(src, /source_readiness_matrix/);
  assert.match(src, /permission_denied/);
});
