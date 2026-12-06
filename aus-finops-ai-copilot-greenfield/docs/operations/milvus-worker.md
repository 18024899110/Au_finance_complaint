# Milvus Worker Operations

The Milvus Worker is this application's index-writing process, not the Milvus Server. It accepts a PostgreSQL job ID from Celery, claims the job conditionally with a lease, loads authoritative chunks, upserts deterministic entity IDs, performs Strong primary-key readback, and reconciles the source before readiness promotion.

Outbox delivery is at-least-once. `search_index_jobs` is the authoritative work table. A second delivery that cannot claim the current lease exits without writing. A stale owner cannot heartbeat or finish a job. Index failure keeps the source unavailable; no API, Agent, or ordinary ingestion worker may write Milvus.

Milvus is a rebuildable replica. PostgreSQL validates tenant, Case, lifecycle, source version, content hash, and effective status before content is used. Collection activation and retrieval configuration are Plan 04 controls and remain unavailable until their approval and evaluation gates pass.
