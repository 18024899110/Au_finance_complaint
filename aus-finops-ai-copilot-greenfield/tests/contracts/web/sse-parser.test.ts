import assert from "node:assert/strict";
import test from "node:test";

import { frameToRunEvent, parseSseFrames } from "@/lib/sse/parser";
import { acceptRunEvents, nextConnectionState, nextCursor } from "@/lib/sse/reducer";

test("SSE parser preserves incomplete frames for the next network chunk", () => {
  const first = parseSseFrames("id: 7\nevent: run_started\ndata: {\"ok\":true}\n\n" + "id: 8\nevent:");
  assert.equal(first.frames.length, 1);
  assert.equal(first.remainder, "id: 8\nevent:");
  const event = frameToRunEvent(first.frames[0], "run-1");
  assert.deepEqual(event?.eventId, 7);
  assert.deepEqual(event?.payload, { ok: true });
});

test("SSE event reducer is idempotent across reconnect backfill", () => {
  const one = { eventId: 1, runId: "run-1", eventType: "run_started" as const, payload: {} };
  const two = { eventId: 2, runId: "run-1", eventType: "run_completed" as const, payload: {} };
  const events = acceptRunEvents([one], [one, two]);
  assert.deepEqual(events.map((event) => event.eventId), [1, 2]);
  assert.equal(nextCursor(events, null), 2);
});

test("SSE connection state distinguishes reconnect from terminal completion", () => {
  const idle = { phase: "idle" as const, lastCursor: null, retryCount: 0, lastErrorCode: null };
  assert.equal(nextConnectionState(nextConnectionState(idle, "connect"), "disconnect").phase, "reconnecting");
  assert.equal(nextConnectionState(idle, "terminal").phase, "terminal");
});
