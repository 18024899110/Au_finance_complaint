# ADR 008: Attachment Safety And Evidence Ledger

## Status

Accepted for the Greenfield development environment.

## Decision

- PostgreSQL is authoritative for attachment memberships, immutable source versions, pages, parent/child chunks, Evidence, processing jobs, index jobs, and readiness.
- Application object storage holds original and sanitized business files. Milvus holds only rebuildable search projections and is written only by the Milvus Worker.
- The sanitized PDF is the only page, locator, citation, and OCR-quality coordinate system. OCR quality is retained only per page as `normal` or `low_confidence_ocr`; optional scores are diagnostics, not truth probabilities.
- One searchable Child creates one durable indexing job. A source can become `ready` or `ready_with_warning` only after deterministic upsert, Strong readback, and source reconciliation.
- Evidence is appended through Evidence Service. Conflicts create disputed successors and relations; correction and withdrawal preserve provenance. A human attestation adds independent supporting Evidence and never overwrites OCR quality or resolves a dispute automatically.
- Every attachment and Evidence API operation is tenant and Case scoped. Safe content uses only a sanitized reference; original object keys and public object URLs are never returned.

## Consequences

Outbox is delivery metadata, while processing and index jobs are authoritative work state. Duplicate delivery, stale leases, and Worker crashes cannot create another authoritative Evidence item or indexed entity. Missing safety dependencies, retrieval configuration, safe-document reader, or server-issued preview receipt fail closed.

## Deferred Activation

The Document/OCR Gold Set and report harness exists, but no OCR threshold, candidate configuration, or locked-holdout run is approved. The safe-document reader and quarantine preview receipt have unavailable default adapters. Those capabilities remain disabled rather than using a permissive fallback.
