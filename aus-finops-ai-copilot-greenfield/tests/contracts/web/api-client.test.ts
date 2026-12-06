import assert from "node:assert/strict";
import test from "node:test";

import { ApiClientError, CaseApiClient, apiTransportPath } from "@/lib/api/client";

test("browser API requests use the same-origin BFF by default", () => {
  assert.equal(apiTransportPath("/api/v1/session"), "/api/backend/api/v1/session");
  assert.equal(
    apiTransportPath("/api/v1/cases/123/attachments"),
    "/api/backend/api/v1/cases/123/attachments",
  );
});

test("explicit server-side base URLs preserve their governed backend path", () => {
  assert.equal(
    apiTransportPath("/api/v1/session", "http://api.internal:8001"),
    "/api/v1/session",
  );
});

test("server-side mutation helper preserves the explicit backend boundary", async () => {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const client = new CaseApiClient({
    baseUrl: "http://api.internal:8001",
    fetcher: async (input, init) => {
      calls.push({ url: String(input), init });
      return new Response(JSON.stringify({ accepted: true }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    },
  });

  assert.deepEqual(await client.requestMutation<{ accepted: boolean }>("/api/v1/runs/123/cancel"), {
    accepted: true,
  });
  assert.equal(calls[0]?.url, "http://api.internal:8001/api/v1/runs/123/cancel");
  assert.equal(calls[0]?.init?.method, "POST");
  assert.equal(new Headers(calls[0]?.init?.headers).get("x-csrf-token"), null);
});

test("case creation uses the governed mutation boundary", async () => {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const client = new CaseApiClient({
    baseUrl: "http://api.internal:8001",
    fetcher: async (input, init) => {
      calls.push({ url: String(input), init });
      return new Response(JSON.stringify({ case_id: "case-1" }), { status: 201 });
    },
  });

  await client.createCase();

  assert.equal(calls[0]?.url, "http://api.internal:8001/api/v1/cases");
  assert.equal(calls[0]?.init?.method, "POST");
});

test("mutation failures remain typed API errors", async () => {
  const client = new CaseApiClient({
    baseUrl: "http://api.internal:8001",
    fetcher: async () =>
      new Response(JSON.stringify({ detail: "access_denied" }), {
        status: 403,
        headers: { "content-type": "application/json" },
      }),
  });
  await assert.rejects(
    () => client.requestMutation("/api/v1/runs/123/cancel"),
    (error: unknown) => error instanceof ApiClientError && error.code === "access_denied",
  );
});

test("attachment upload uses an idempotent mutation and browser-safe size header", async () => {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const client = new CaseApiClient({
    baseUrl: "http://api.internal:8001",
    fetcher: async (input, init) => {
      calls.push({ url: String(input), init });
      return new Response(JSON.stringify({ attachment_id: "a" }), { status: 202 });
    },
  });
  const file = new File(["hello"], "evidence.pdf", { type: "application/pdf" });

  await client.uploadAttachment("case-1", file);

  const headers = new Headers(calls[0]?.init?.headers);
  assert.equal(calls[0]?.url, "http://api.internal:8001/api/v1/cases/case-1/attachments");
  assert.equal(headers.get("x-content-length"), "5");
  assert.match(headers.get("idempotency-key") ?? "", /^[0-9a-f-]{36}$/);
  assert.equal(calls[0]?.init?.body, file);
});

test("conversation command serializes only the approved message contract", async () => {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const client = new CaseApiClient({
    baseUrl: "http://api.internal:8001",
    fetcher: async (input, init) => {
      calls.push({ url: String(input), init });
      return new Response(JSON.stringify({ accepted: true }), { status: 202 });
    },
  });

  await client.createTurn("conversation-1", "请检查政策适用性", "case_question");

  assert.equal(calls[0]?.url, "http://api.internal:8001/api/v1/conversations/conversation-1/turns");
  assert.deepEqual(JSON.parse(String(calls[0]?.init?.body)), {
    message: "请检查政策适用性",
    turn_type: "case_question",
  });
  assert.equal(new Headers(calls[0]?.init?.headers).get("content-type"), "application/json");
});
