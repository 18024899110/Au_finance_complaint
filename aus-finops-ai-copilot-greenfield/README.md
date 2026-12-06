# AUS FinOps AI Copilot

Greenfield implementation of the approved Case-level, auditable, multi-Agent RAG copilot for
Australian financial-complaint staff.

The authoritative design is in
`../docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`.

## Development status

Implementation slices from Plans 01-09 are present for the current development scope and are
verified only within the recorded test suites. Background Agent execution, stable retrieval Alias
activation, OCR candidate
activation, safe-document preview, DOCX/PDF rendering, real browser role/accessibility
verification and historical experience retrieval remain fail-closed until their exact evaluation, security,
privacy, external-dependency and human-approval gates are satisfied. The current readiness report
is `docs/validation/plan09-final-readiness.md`; its conclusion is intentionally
`not_ready_for_feature_activation`. Production deployment, production-data import, legacy
compatibility, public chatbot, generic vector search, and automated customer delivery remain out
of scope.

The Web browser gate uses the pinned `@playwright/test` dependency. Install its bundled Chromium
before running `pnpm --filter aus-finops-ai-copilot-web run test:browser`; missing browser binaries
are an explicit failed gate, not a skip. A developer with Microsoft Edge may additionally run
`$env:PLAYWRIGHT_CHANNEL='msedge'; pnpm --filter aus-finops-ai-copilot-web run test:browser` for
real-browser behavior verification, but that result does not replace the bundled Chromium gate.

## Local development

Use Python 3.12 and Docker Desktop. The bootstrap script creates an ignored `.env` with unique,
local-only secrets. Do not copy the example placeholders into a running environment.

```powershell
.\infrastructure\scripts\bootstrap_dev.ps1
docker compose up -d --wait
docker compose --profile bootstrap run --rm application-minio-bootstrap
docker compose --profile api up -d --build --wait
# Enable the isolated ClamAV/CDR/OCR profile for attachment processing.
docker compose --profile file-safety up -d --build --wait clamav document-sanitizer
```

The development-only endpoints are bound to loopback: API `http://127.0.0.1:8001/health`,
PostgreSQL `5433`, Redis `6380`, application MinIO `9010/9011`, and Milvus `19531` by default.
Application MinIO and the MinIO instance used internally by Milvus have distinct networks and
volumes. The latter has no host port.

The bootstrap profile creates the `case-attachments` bucket and the application-only object-storage
account. It is the only local development command that receives the MinIO administrator credential;
the API receives only the restricted `APPLICATION_S3_*` account and fails closed when it is absent.

Validate the checked local configuration and infrastructure contracts with:

```powershell
.\infrastructure\scripts\verify_compose.ps1
.\.venv\Scripts\python.exe -m pytest tests/infrastructure -q
```

The API health endpoint deliberately performs no database, storage, Milvus, retrieval or business
data operation. Domain endpoints are introduced only by their owning implementation plans.

## Chinese handoff documents

- [中文使用说明书](docs/中文使用说明书.md)
- [最终验收清单](docs/最终验收清单.md)
- [人工审批与生产演练记录模板](docs/人工审批与生产演练记录模板.md)
- [机器可读最终交付状态](docs/validation/final-delivery-status.json)

The current status remains `not_ready_for_feature_activation` until the documented evaluation,
security, human-approval, and production-drill gates are completed.

## Repository navigation

- [Documentation map](docs/README.md)
- [Test suite map](tests/README.md)
- [Gold Set assets](artifacts/goldset/README.md)
