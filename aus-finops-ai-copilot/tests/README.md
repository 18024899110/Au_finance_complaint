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
pytest

# API only
pytest apps/api/tests/ -v

# Integration (requires Docker infrastructure)
pytest tests/integration/ -v --tb=short
```

## Test strategy

- **Unit tests**: Mock external dependencies (DB, Redis, LLM). Fast.
- **Integration tests**: Use real PostgreSQL and Redis from Docker Compose. Slow but authoritative.
- **Evaluation tests** (Phase 10): Run the full LangGraph workflow against the evaluation dataset. Measures classification accuracy, retrieval relevance, and citation quality.

Note: Integration tests require infrastructure running (`docker compose up -d postgres redis`).
