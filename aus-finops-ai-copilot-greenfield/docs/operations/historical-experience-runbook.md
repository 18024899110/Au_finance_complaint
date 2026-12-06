# Historical Experience Operations Runbook

## Status and ownership

Tenant historical experience is default-off. It is a same-tenant, non-authoritative reference
capability for Case Q&A and Draft only. It is not Evidence, policy, a Citation source, model
training data, a historical Draft browser, or a replacement for current-Case verification.

The Case Handler cannot search or publish historical experience. A Compliance Reviewer completes
the privacy review. A different Knowledge Manager completes knowledge publication. Two distinct
System Administrators must approve the exact tenant enablement configuration. A service account or
worker may perform an already-approved technical operation but cannot act as a human approver.

## Daily checks

Run from the Greenfield repository root:

```powershell
.\.venv\Scripts\python.exe scripts\verify_plan07.py
docker compose run --rm --no-deps api python -m alembic -c /app/apps/api/alembic.ini current
```

The verifier currently exits `2` after implementation evidence succeeds because activation remains
blocked pending governed evidence. Treat exit `1` as a failed technical check and exit `2` as a
safe activation refusal. Record both command output and report/configuration hashes in the private
verification record. Do not change a tenant configuration merely to make the verifier exit `0`.

## Candidate backlog and privacy hard block

1. Confirm the Case is formally closed and eligible under an approved cooling-off policy.
2. If source data, a policy reference, detector, generalization rule, aggregate risk profile, or
   Model Gateway approval is missing or stale, leave the candidate non-publishable. Do not guess a
   threshold or substitute raw Case data.
3. A High or Critical re-identification result is non-reviewable: exclude and quarantine the
   candidate, record the immutable reason code, and do not create searchable chunks.
4. A privacy reviewer receives only the sanitized candidate and required findings. Verify that the
   temporary pseudonym mapping has been deleted before human review. Mapping retention is at most
   24 hours and its deletion proof is mandatory.
5. A different Knowledge Manager may review only after an approved privacy decision binds the exact
   immutable version and content hash.

## Indexing, reconciliation, and retrieval

Publication creates authoritative PostgreSQL chunks, `search_index_jobs`, and an Outbox event in
one transaction. The Dispatcher sends only `job_id`. The dedicated Milvus Worker claims that job,
upserts deterministic entity IDs, performs Strong primary-key readback, and records a source-level
reconciliation manifest before the version becomes published.

If a job lease expires or a worker crashes, recover the same durable job. Do not manually insert a
Milvus record or mark a job complete. If reconciliation, Strong readback, hash validation, the
physical collection, or a required dependency fails, keep retrieval stopped and investigate the
authoritative PostgreSQL job and verification records. Milvus is a rebuildable projection, never
the source of business truth.

Q&A and Draft use only a server-built controlled classification projection. A returned Milvus
candidate is revalidated in PostgreSQL for tenant, lifecycle, content hash, privacy assessment,
two approvals, current version, rescan state, collection configuration, and source status before
the sanitized text is hydrated. Log no original or rewritten query text.

## Rescan, suspension, withdrawal, and Draft invalidation

When a scheduled or event-triggered rescan is due, dispatch its durable rescan job. A pending or
running overdue job blocks retrieval. A detector failure or new high-risk result suspends the
published version before physical Milvus cleanup. Do not restore availability until the approved
rescan policy, risk decision, reconciliation, and all affected Draft checks have completed.

For a privacy incident, suspected disclosure, wrong-tenant result, hash mismatch, or inappropriate
experience use:

1. An authorized person immediately engages the tenant experience Kill Switch.
2. Suspend or withdraw the affected version; this must schedule durable Milvus deletion work.
3. Use the immutable usage records to identify impacted Draft approvals. Invalidate them and require
   a full Citation and Compliance run before any new approval or export.
4. Preserve audit and operational receipts. Do not edit historical decisions, usage rows, or
   pseudonym-deletion records in place.
5. Recovery requires the required independent review, exact configuration/report hash binding, no
   overdue rescans, and a separately governed Kill Switch restore decision.

## Enablement and production change control

Before controlled tenant enablement, retain an approved Plan 01 evaluation report covering privacy,
re-identification, retrieval quality, no-answer behavior, tenant isolation, latency, and capacity.
The report is evidence only: `activation_eligible` remains `false`. Record the exact detector,
generalization, retrieval, cooling-off, rescan, retention, quota, configuration, and report hashes.

Production migration, topology, cutover, rollback, and Kill Switch drills are outside this
development runbook. Do not copy production Case data into development, convert legacy
`historical_case` rows automatically, or activate the `tenant_experience_chunks` Alias without its
separate dual Knowledge Manager approval and completed safety/reconciliation gates.
