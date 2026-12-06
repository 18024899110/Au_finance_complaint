# ADR 011: Official Conditional ETag Protection

## Status

Accepted on 2026-08-17.

## Context

An HTTP `If-None-Match` request needs the upstream's original ETag. A one-way HMAC fingerprint is
appropriate for receipts and diagnostics but cannot reconstruct that value. Persisting the raw ETag
in a receipt, audit record, API response, or application log would widen the data exposed outside
the approved official-policy synchronization Worker.

## Decision

The approved official-policy Worker encrypts a response ETag before it reaches PostgreSQL. The
latest protected validator is keyed by `(source_id, source_config_version)` and holds only
ciphertext, Worker key reference, HMAC fingerprint, optional `Last-Modified`, and a technical
version. The Worker decrypts it only to construct the next `If-None-Match` request.

`official_sync_receipts`, attempts, audit records, and public/API read models retain at most the
fingerprint and scalar response metadata. They never contain the raw ETag or its ciphertext. A
completion transaction writes the receipt and validator together; the database rejects partially
stored ETag triples. Development generates the encryption key into the Worker-only environment;
production key-provider choice remains an operational deployment decision and must preserve this
Worker-only decryption boundary.

## Consequences

Conditional HTTP requests retain their normal 304 efficiency without treating a fingerprint as an
ETag. A missing response ETag never blocks safe synchronization: a fetched response clears an old
ETag and can still use `Last-Modified` where available. This is an implementation refinement, not
a change to official-source approval, source scope, receipt, audit, or safety rules.
