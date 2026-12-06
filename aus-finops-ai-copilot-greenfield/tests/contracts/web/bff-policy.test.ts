import assert from "node:assert/strict";
import test from "node:test";

import {
  isAllowedBackendMutationPath,
  isAllowedBackendPath,
  isAllowedBackendRequest,
  isTrustedMutationOrigin,
} from "@/app/api/backend/bff-policy";

const CASE_ID = "123e4567-e89b-12d3-a456-426614174000";

test("BFF only allows registered read projections", () => {
  assert.equal(isAllowedBackendPath("/api/v1/cases"), true);
  assert.equal(isAllowedBackendPath(`/api/v1/cases/${CASE_ID}/attachments`), true);
  assert.equal(isAllowedBackendPath(`/api/v1/drafts/${CASE_ID}/compliance`), true);
  assert.equal(isAllowedBackendPath(`/api/v1/cases/${CASE_ID}/search`), false);
  assert.equal(isAllowedBackendPath(`/api/v1/collections/case_attachment_chunks`), false);
});

test("BFF rejects query strings to prevent caller-controlled scope and retrieval options", () => {
  assert.equal(isAllowedBackendRequest(`/api/v1/session`, ""), true);
  assert.equal(isAllowedBackendRequest(`/api/v1/session`, "?tenant_id=other"), false);
  assert.equal(isAllowedBackendRequest(`/api/v1/cases/${CASE_ID}/evidence`, "?top_k=100"), false);
});

test("BFF only allows explicitly registered mutations", () => {
  assert.equal(isAllowedBackendMutationPath("/api/v1/cases"), true);
  assert.equal(isAllowedBackendMutationPath(`/api/v1/cases/${CASE_ID}/conversation/start`), true);
  assert.equal(isAllowedBackendRequest(`/api/v1/runs/${CASE_ID}/cancel`, "", "POST"), true);
  assert.equal(isAllowedBackendRequest(`/api/v1/runs/${CASE_ID}`, "", "POST"), false);
  assert.equal(isAllowedBackendRequest(`/api/v1/cases/${CASE_ID}/evidence`, "", "POST"), false);
  assert.equal(isAllowedBackendRequest(`/api/v1/runs/${CASE_ID}/cancel`, "", "DELETE"), false);
});

test("mutations require an exact trusted Origin", () => {
  assert.equal(isTrustedMutationOrigin("http://localhost:3000", "http://localhost:3000"), true);
  assert.equal(isTrustedMutationOrigin("http://evil.example", "http://localhost:3000"), false);
  assert.equal(isTrustedMutationOrigin(null, "http://localhost:3000"), false);
  assert.equal(
    isTrustedMutationOrigin("https://copilot.example", "http://localhost:3000", "https://copilot.example"),
    true,
  );
});

test("local development accepts equivalent loopback hostnames on the same port", () => {
  assert.equal(
    isTrustedMutationOrigin("http://127.0.0.1:3001", "http://127.0.0.1:3001", "http://localhost:3001", true),
    true,
  );
  assert.equal(
    isTrustedMutationOrigin("http://127.0.0.1:3002", "http://127.0.0.1:3002", "http://localhost:3001", true),
    false,
  );
  assert.equal(
    isTrustedMutationOrigin("https://127.0.0.1:3001", "https://127.0.0.1:3001", "https://localhost:3001", true),
    false,
  );
  assert.equal(
    isTrustedMutationOrigin("http://127.0.0.1:3001", "http://127.0.0.1:3001", "http://localhost:3001"),
    false,
  );
});
