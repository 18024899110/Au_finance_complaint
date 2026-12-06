# Plan 03 Migration Notes

Plan 03 migrations are additive. They create attachment authority records, source/page/chunk records, durable processing and index work, Evidence events, conflict records, source-view receipts, and human attestations.

The Greenfield database contains no legacy data import. Future legacy attachments must enter as `legacy_reference`; they are not indexed or Evidence until an authorized explicit reprocessing flow succeeds. Old citations and historical content are not promoted automatically.

Forward migration and reconciliation are the recovery strategy. Downgrade refuses to delete populated Plan 03 audit or Evidence tables. If an application rollback is needed, restore the previous binary and leave additive PostgreSQL tables inert. Milvus copies are rebuilt or switched through approved Alias/configuration controls, never treated as business truth.
