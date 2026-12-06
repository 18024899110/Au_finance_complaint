# 0008 Attachment and Evidence Ledger

This migration is additive and targets the Greenfield development database only. It creates the
authoritative attachment, source, page, chunk, index job, and Evidence Ledger tables required by
Plan 03. PostgreSQL remains business truth; it does not write Milvus or enqueue Celery work.

The Greenfield project contains no legacy attachment, chunk, citation, or historical Case data. The
migration therefore records the deterministic checksum for an empty legacy input and never imports
from `../aus-finops-ai-copilot/`. A future import is a separate, approved data-migration project.

OCR quality is persisted once per sanitized PDF page only. The page record stores a classification,
optional diagnostic score, engine/version, preprocessing configuration, processing time or manifest
reference, and locators. It deliberately has no word, block, or table-cell confidence field.

Forward migration is the recovery path for every non-empty upgraded environment. A downgrade is
permitted only while every Plan 03 domain table is empty; it then removes the new tables and the
Greenfield-only migration receipt. It refuses to delete attachment, index, Evidence, or review data.
No production execution, production data import, automatic reprocessing, task dispatch, attachment
readiness, or external file-safety dependency activation is authorized by this migration.
