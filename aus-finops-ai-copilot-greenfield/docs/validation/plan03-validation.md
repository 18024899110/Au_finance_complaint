# Plan 03 Validation Record

Date: 2026-08-17. Scope: Greenfield development environment only.

| Check | Actual result |
| --- | --- |
| Full project test suite | `216 passed, 27 skipped` before environment-gated integrations |
| PostgreSQL attachment/Evidence migration and repository integrations | `11 passed` |
| Application MinIO integration | `1 passed` |
| ClamAV/CDR/OCR isolated integration and EICAR test | `8 passed, 11 deselected` |
| Attachment/Evidence/Run-gate API regression | `16 passed` |
| OpenAPI tooling | `5 passed`; Plan 02 to Plan 03 reports no breaking changes |
| Alembic | `upgrade head`, `downgrade -1`, `upgrade head`, then `0014_evidence_attest (head)` |
| Ruff | passed |
| Mypy | `Success: no issues found in 173 source files` |
| Dependency consistency | `pip check` passed |
| Docker Compose | file-safety and Milvus configuration validates; PostgreSQL, application MinIO, ClamAV, sanitizer, Milvus, etcd, Milvus MinIO, Redis, and API were healthy |

The skipped tests in the first command were only environment-gated integration tests. The applicable PostgreSQL, MinIO, ClamAV/CDR/OCR tests were rerun with their required development-only environment gates and are listed above.

## Not Activation Approval

This record does not approve OCR thresholds, OCR candidate selection, retrieval configuration, stable Alias activation, runtime retrieval, or production use. The Document/OCR harness remains non-activating until the user approves a bounded candidate space and Plan 01 protocol evidence. The safe-document reader and server-issued quarantine preview receipt remain unavailable by design, so their endpoints fail closed.
