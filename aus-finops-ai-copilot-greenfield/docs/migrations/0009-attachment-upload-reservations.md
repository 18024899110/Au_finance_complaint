# 0009 Upload Reservations

Revision `0009_upload_reservations` adds `attachment_upload_reservations`.

The table is PostgreSQL business truth for an upload that has passed authorization and budget
admission but may still be streaming to quarantine storage. It reserves the Case file-count and
byte budget before object upload, carries server-generated attachment/source/version identifiers,
and records only an opaque storage key after durable upload. It stores no filename, object URL,
or attachment body.

States are `reserved`, `stored`, `completed`, `failed`, and `orphaned`. A quarantined S3 object
starts with the `admission_state=uncommitted` tag. The application changes it to `committed` only
after the transaction creates the Attachment, Evidence Source/version, processing job, Outbox
event, and audit record. The future janitor must reconcile uncommitted objects against this table
and PostgreSQL truth before deleting anything.

The migration is additive and transactional. Downgrade is allowed only while the table is empty;
otherwise it fails rather than discarding a recoverable upload record. The forward recovery path is
to deploy the corrected application and reconcile unfinished reservations, not to delete rows.
