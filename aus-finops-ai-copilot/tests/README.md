# Tests

Integration and end-to-end tests for AUS FinOps AI Copilot.

## Structure

```
tests/
├── integration/      # Cross-service integration tests (API + DB)
├── e2e/              # End-to-end workflow tests (Phase 5+)
└── fixtures/         # Shared test fixtures and factories
```

Per-service unit tests live alongside the service code:
- `apps/api/tests/`   — FastAPI route and service unit tests
- `apps/worker/tests/` — Celery task unit tests

## Running tests

```bash
# All tests
python -m pytest

# Unit tests without external infrastructure
python -m pytest -m "not integration and not milvus" -q

# PostgreSQL integration tests
python -m pytest -m postgres -q

# Milvus integration tests
python -m pytest -m milvus -q
```

PostgreSQL tests require `TEST_DATABASE_URL`. Its database name must end in `_test`; the test
harness rejects `copilot`, `finops`, empty names, and every non-test suffix before connecting.

## Test strategy

- **Unit tests**: Mock external dependencies (DB, Redis, LLM). Fast.
- **Integration tests**: Use real PostgreSQL and Redis from Docker Compose. Slow but authoritative.
- **Evaluation tests** (Phase 10): Run the full LangGraph workflow against the evaluation dataset. Measures classification accuracy, retrieval relevance, and citation quality.

Note: Integration tests require the relevant Docker Compose services. A skipped infrastructure
gate is not evidence that a plan passed.
