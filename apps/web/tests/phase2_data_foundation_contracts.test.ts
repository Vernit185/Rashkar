import test from "node:test";
import assert from "node:assert/strict";

import type * as ClientModule from "../lib/api/client";

const clientMod: typeof ClientModule = await import(
  new URL("../lib/api/client.ts", import.meta.url).href
);
const { dataFoundationApi } = clientMod;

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

test("dataFoundationApi calls readiness, sources, canonical APY ingest, and evidence review endpoints", async () => {
  const mock = withMockFetch(() =>
    new Response(
      JSON.stringify({
        generated_at: "2026-12-17T18:50:00Z",
        subjects: [],
        sources: [],
        validation_summary: { error_count: 0, warning_count: 0 },
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    )
  );
  try {
    await dataFoundationApi.getReadiness();
    assert.ok(mock.calls[0].url.endsWith("/api/v1/data-foundation/readiness"));

    await dataFoundationApi.listSources();
    assert.ok(mock.calls[1].url.endsWith("/api/v1/data-foundation/sources"));

    await dataFoundationApi.ingestCanonicalApy("1997-2019-canonical");
    assert.equal(mock.calls[2].init?.method, "POST");
    assert.ok(
      mock.calls[2].url.includes(
        "/api/v1/data-foundation/apy/ingest-canonical?version_label=1997-2019-canonical"
      )
    );

    await dataFoundationApi.reviewEvidence("cand-1", {
      target_status: "approved",
      comment: "Reviewed citation",
      reviewed_zone_code: "SC",
    });
    assert.equal(mock.calls[3].init?.method, "POST");
    assert.ok(mock.calls[3].url.endsWith("/api/v1/data-foundation/evidence/cand-1/review"));
    const body = JSON.parse(String(mock.calls[3].init?.body));
    assert.equal(body.target_status, "approved");
    assert.equal(body.reviewed_zone_code, "SC");
  } finally {
    mock.restore();
  }
});
