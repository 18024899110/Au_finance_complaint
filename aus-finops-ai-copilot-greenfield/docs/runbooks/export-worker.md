# Export Worker

## Purpose

The Export Worker renders an already-approved Draft asynchronously. It does not make approval
decisions, deliver a document to a complainant, or trust a Celery result as business truth.

## Processing Contract

1. Dispatcher delivers only `export_job_id` from the transactional Outbox.
2. The Worker loads the authoritative job, claims it with a PostgreSQL lease and records a
   heartbeat while working.
3. Before render and before publishing an artifact, it reruns export eligibility for the exact
   Draft content hash, approval, Compliance result, basis, Citation set, scope and Kill Switch.
4. A stale approval or blocking condition changes the job to `blocked`; it must not render or
   publish an artifact.
5. Retry and watchdog recovery use the same job identity. Deterministic artifact identity,
   lease/CAS checks and object checksum prevent duplicate publication.

## Renderer Boundary

DOCX/PDF rendering remains disabled until an approved Docker renderer image, font manifest,
license/security assessment, crash matrix and fidelity evaluation are present. Do not substitute a
host office installation, floating image tag, or ad-hoc renderer.

Application copy and download gates are not DRM. They re-authorize every application request and
record controlled receipts, but cannot prevent an authorized person from taking a screenshot,
retyping displayed content or using operating-system capture tools.

## Incident Handling

- Pause the export Kill Switch for immediate containment. Existing raw object keys never grant
  access through the application download endpoint.
- Preserve job, audit and receipt references. Do not add Draft text, Finding text, reviewer
  reasons or object-store credentials to incident notes.
- After the underlying issue is corrected, let the watchdog or controlled retry claim the same
  durable job. Do not create a replacement job merely to retry a crashed Worker.
