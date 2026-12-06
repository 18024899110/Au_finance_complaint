# Attachment Processing Operations

## Safe Inspection

Inspect only metadata, state, reason codes, job identifiers, leases, and audit references. Do not place filenames, raw text, OCR text, object keys, vectors, prompts, or tool results in logs or tickets.

## State And Recovery

An attachment progresses through `uploaded`, `scanning`, `parsing`, `ocr` or `indexing`, then `ready` or `ready_with_warning`. `quarantined`, `failed`, and `legacy_reference` block a Case run. Only `ready_with_warning` is searchable with an explicit OCR warning; it cannot alone establish a high-materiality fact.

Each processing job has a lease, heartbeat, owner and version. A Worker that loses its lease must stop. The Watchdog makes an expired eligible job retryable; the next delivery only carries its job ID and the Worker reloads PostgreSQL state.

## Quarantine And Reprocessing

Malware and deterministic threats are never releasable. Human-reviewable content requires a request and an independent Compliance Reviewer approval, then restarts at scanning. Existing API release requests fail closed until the server can issue a safe-preview receipt.

Reprocessing is only for `legacy_reference` or explicit retryable failure codes. It creates a new source version, job, and Outbox event; it never edits an old source version. Reprocessing is blocked while a Case has an active Turn.
