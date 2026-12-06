# Test Suite Map

All executable tests live under this directory. Test data and governed Gold Set assets do not; they
live in `../artifacts/goldset/`.

- `unit/`: deterministic domain, service, provider, worker, and API-component tests without a
  deployed dependency stack.
- `integration/`: PostgreSQL, object-storage, migration, reliability, and worker-boundary tests.
- `e2e/`: complete Compose and browser user-flow tests.
- `security/`: authorization, tenant isolation, prompt-injection, file-safety, and export-gate tests.
- `contracts/`: API, tooling, schema, and web-client contract tests.
- `goldset/`: tests for Gold Set contracts, manifests, datasets, candidate runners, and metrics.
- `support/`: shared fixtures, fakes, and factories; it is not a standalone suite.

Run the Python suite with `python -m pytest`. Run web contract tests from `apps/web` with
`pnpm run test:contracts`, and browser tests with `pnpm run test:browser`.
