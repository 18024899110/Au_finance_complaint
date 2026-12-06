# Plan 06 Validation Record

## Current status

Plan 06 is **not eligible for capability activation**. The implemented unit, evaluation, and
renderer-free Compose export-request gates are recorded below, but renderer crash coverage remains
mandatory before this record can become an activation input.

## Implemented evidence

- Immutable Draft, Citation, deterministic Compliance, independent approval, invalidation,
  copy/download/export eligibility, lease/watchdog, Tool Gateway, adversarial Prompt Injection,
  and Draft/Compliance Gold Set tests are listed in `scripts/verify_plan06_gates.py`.
- `tests/e2e/test_plan06_export_compose_e2e.py` starts an isolated Compose project, runs the
  current Alembic head, and uses real JWT Bearer HTTP to verify an approved Draft export request,
  idempotent replay, safe export projection, Job/Outbox/Audit/RunEvent persistence, and disabled
  download. It creates no renderer, artifact, or object output.
- Draft/Compliance Gold Set: `draft-compliance-v1@v1`, dataset SHA-256
  `ec3e3a3b558abfd9b06dbd2ca3ccb5c9ac948c85ef78ac93a73505c4c784536e`.
- Candidate execution remains disabled until a reviewed runtime adapter, report-signing provider,
  approved candidate space, and exact approval evidence are installed.

## Mandatory missing evidence

1. Approved Docker renderer/image/font/security evidence and real DOCX/PDF crash/retry tests.
`scripts/verify_plan06_gates.py` intentionally exits non-zero while any item above is missing.
