# Plan 07 Legacy Historical Case Quarantine

The Greenfield database has no legacy `historical_case` table, upload type, Milvus collection, or
active retrieval path. It intentionally does not import records from the historical application.

The former `POST /api/v1/historical-cases` category now returns `410 Gone` with the stable code
`legacy_historical_case_retired` and the migration state `legacy_reference/quarantined`. This does
not reveal whether another environment contains legacy data.

For a future production migration, an operator must first inventory the legacy schema, create an
immutable migration receipt, label every source `legacy_reference/quarantined`, and verify that no
raw body, chunk, cache key, approval, or Milvus entity is copied into an active Greenfield domain.
Only a separately approved, governed reprocessing workflow may produce a new deidentified
experience candidate. This Plan 07 migration does not grant that authorization.
