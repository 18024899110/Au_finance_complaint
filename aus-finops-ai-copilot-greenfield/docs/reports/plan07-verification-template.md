# Plan 07 Historical Experience Verification Record

**Date:** `YYYY-MM-DD`  
**Environment:** `development | controlled test | production rehearsal`  
**Verifier revision:** `git commit / content hash`  
**Result:** `implementation failed | activation blocked | controlled enablement approved`

## Technical evidence

| Check | Command or artifact | Exact result | Hash / revision |
| --- | --- | --- | --- |
| Source and OpenAPI isolation | `scripts/verify_plan07.py` |  |  |
| Migration head | `alembic current` |  |  |
| Required Plan 07 tests | JUnit XML |  |  |
| Privacy, retrieval, and Milvus worker tests | JUnit XML |  |  |
| Static analysis | Ruff and mypy output |  |  |
| Strong readback and source reconciliation | immutable job/manifest evidence |  |  |
| Legacy quarantine rehearsal | inventory, rerun, cache rebuild, and hash record |  |  |

No skipped, xfailed, deselected, fake-provider, or stale artifact may be recorded as a pass.

## Activation evidence

| Requirement | Evidence reference | Independent approver(s) | Result |
| --- | --- | --- | --- |
| Privacy and re-identification Gold Set |  |  |  |
| Plan 01 protocol, dataset, configuration, and report hashes |  |  |  |
| Human privacy review and knowledge publication separation |  |  |  |
| Tenant feature four-eyes enablement |  |  |  |
| `tenant_experience_chunks` Alias dual approval |  |  |  |
| Capacity, latency, correct-no-answer, and tenant isolation evaluation |  |  |  |
| Production topology, migration rehearsal, cutover, rollback, and Kill Switch drill |  |  |  |

Synthetic reports must state `activation_eligible=false`; they cannot fill an activation-evidence
row. A missing row means the feature remains disabled.

## Operational confirmations

- [ ] Pseudonym mappings were deleted before human review and deletion proof is retained.
- [ ] High/Critical re-identification results were excluded without reviewer override.
- [ ] Suspend, withdraw, rescan failure, and overdue rescan stop retrieval immediately.
- [ ] Affected Draft approvals were invalidated and cannot be copied, downloaded, or exported.
- [ ] Milvus remained a reconciled projection; PostgreSQL authoritative records were retained.
- [ ] Legacy `historical_case` data remained `legacy_reference/quarantined` and outside all active paths.

## Open blockers and forward actions

Record every blocker, owner, due date, configuration/report hash, and the required independent
approval. Do not write an approval conclusion when a safety, privacy, legal, or production-change
blocker remains open.
