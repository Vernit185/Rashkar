import test from "node:test";
import assert from "node:assert/strict";

import type * as ClientModule from "../lib/api/client";

const clientMod: typeof ClientModule = await import(
  new URL("../lib/api/client.ts", import.meta.url).href
);
const { cropKnowledgeApi } = clientMod;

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

test("cropKnowledgeApi sends exact Phase 3 endpoints and parameters", async () => {
  const mock = withMockFetch(() =>
    new Response(
      JSON.stringify([]),
      { status: 200, headers: { "Content-Type": "application/json" } }
    )
  );
  try {
    await cropKnowledgeApi.listCatalogue("Pulses", "annual_seasonal");
    assert.ok(
      mock.calls[0].url.includes(
        "/api/v1/crop-knowledge/catalogue?category=Pulses&cycle_type=annual_seasonal"
      )
    );

    await cropKnowledgeApi.getProfile("jowar", { zone_code: "SC", district_name: "Solapur" });
    assert.ok(
      mock.calls[1].url.includes(
        "/api/v1/crop-knowledge/crops/jowar?zone_code=SC&district_name=Solapur"
      )
    );

    await cropKnowledgeApi.getCoverage({ zone_code: "AR", season_code: "kharif" });
    assert.ok(
      mock.calls[2].url.includes(
        "/api/v1/crop-knowledge/coverage?zone_code=AR&season_code=kharif"
      )
    );
  } finally {
    mock.restore();
  }
});
