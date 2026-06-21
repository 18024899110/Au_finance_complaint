"""
Document service — knowledge base document management.

Phase 2: metadata queries (list, get, versions, attachments).
Phase 3: file upload (S3/MinIO), version creation, ingestion pipeline trigger.

Documents are the ground-truth knowledge used by the retrieval
node to populate evidence. Every AI-generated claim must be traceable
to a document chunk — this is enforced in the citation verification
service (Phase 6).
"""
import asyncio
import hashlib
import io
import math
import uuid

import structlog
from fastapi import HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document, DocumentVersion, CaseAttachment
from app.repositories.document_repository import (
    DocumentRepository, ChunkRepository, CaseAttachmentRepository
)
from app.repositories.audit_repository import AuditRepository
from app.schemas.documents import (
    DocumentResponse, DocumentListResponse,
    DocumentVersionResponse, CaseAttachmentResponse,
)

logger = structlog.get_logger(__name__)


class DocumentService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.doc_repo = DocumentRepository(session)
        self.chunk_repo = ChunkRepository(session)
        self.attachment_repo = CaseAttachmentRepository(session)
        self.audit_repo = AuditRepository(session)

    async def list_documents(
        self,
        tenant_id: str,
        document_type: str | None = None,
        product_area: str | None = None,
        ingestion_status: str | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> DocumentListResponse:
        """Paginated document list with optional filters."""
        tenant_uuid = uuid.UUID(tenant_id)
        offset = (page - 1) * page_size

        docs, total = await self.doc_repo.list_by_tenant(
            tenant_id=tenant_uuid,
            document_type=document_type,
            product_area=product_area,
            ingestion_status=ingestion_status,
            offset=offset,
            limit=page_size,
        )

        items = []
        for doc in docs:
            chunk_count = await self.chunk_repo.count_active_for_document(doc.document_id)
            items.append(self._to_response(doc, chunk_count))

        return DocumentListResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            pages=math.ceil(total / page_size) if total else 0,
        )

    async def get_document(
        self, document_id: uuid.UUID, tenant_id: str
    ) -> DocumentResponse | None:
        """Fetch a single document — tenant-scoped."""
        doc = await self.doc_repo.get_by_id_and_tenant(document_id, uuid.UUID(tenant_id))
        if doc is None:
            return None
        chunk_count = await self.chunk_repo.count_active_for_document(document_id)
        return self._to_response(doc, chunk_count)

    async def list_versions(
        self, document_id: uuid.UUID, tenant_id: str
    ) -> list[DocumentVersionResponse]:
        """Return version history for a document — verifies tenant access first."""
        doc = await self.doc_repo.get_by_id_and_tenant(document_id, uuid.UUID(tenant_id))
        if doc is None:
            return []
        versions = await self.doc_repo.list_versions(document_id)
        return [self._version_to_response(v) for v in versions]

    async def list_case_attachments(
        self, case_id: uuid.UUID, tenant_id: str
    ) -> list[CaseAttachmentResponse]:
        """Return all attachments on a specific case."""
        # CaseAttachment has tenant_id for direct scoping
        attachments = await self.attachment_repo.list_for_case(case_id)
        # Filter to tenant — case attachment repository doesn't scope by tenant,
        # but the parent case router already verified tenant access
        return [self._attachment_to_response(a) for a in attachments]

    async def upload_document(
        self,
        file: UploadFile,
        document_type: str,
        product_area: str,
        uploader_id: str,
        tenant_id: str,
        sensitivity: str = "internal",
        title: str | None = None,
    ) -> DocumentResponse:
        """
        Upload a knowledge base document:
          1. Create Document + DocumentVersion DB records (status = pending)
          2. Store file in S3/MinIO
          3. Enqueue Celery ingestion task (parse → chunk → embed → index)

        The operation returns immediately; ingestion runs asynchronously.
        Poll GET /documents/{id} to check ingestion_status.
        """
        tenant_uuid = uuid.UUID(tenant_id)
        uploader_uuid = uuid.UUID(uploader_id)
        doc_id = uuid.uuid4()
        ver_id = uuid.uuid4()
        original_filename = file.filename or "upload"
        content_type = file.content_type or "application/octet-stream"
        document_title = title or original_filename

        # ── Read file once ─────────────────────────────────────────────────────
        raw_bytes = await file.read()
        file_size = len(raw_bytes)
        checksum = hashlib.sha256(raw_bytes).hexdigest()

        # ── Create Document record ─────────────────────────────────────────────
        doc = Document(
            document_id=doc_id,
            tenant_id=tenant_uuid,
            title=document_title,
            document_type=document_type,
            product_area=product_area,
            sensitivity=sensitivity,
            ingestion_status="pending",
            uploaded_by=uploader_uuid,
        )
        self.session.add(doc)
        await self.session.flush()

        # ── Create DocumentVersion record ──────────────────────────────────────
        storage_path_placeholder = f"{tenant_id}/{doc_id}/{ver_id}/{original_filename}"
        ver = DocumentVersion(
            version_id=ver_id,
            document_id=doc_id,
            version_number=1,
            storage_path=storage_path_placeholder,
            original_filename=original_filename,
            content_type=content_type,
            file_size_bytes=file_size,
            checksum=checksum,
            status="active",
        )
        self.session.add(ver)
        await self.session.flush()

        # ── Upload to S3/MinIO (synchronous boto3 in executor) ─────────────────
        def _upload():
            from app.storage.s3_client import S3Client
            s3 = S3Client()
            path, _ = s3.upload_document(
                file_obj=io.BytesIO(raw_bytes),
                tenant_id=tenant_id,
                document_id=str(doc_id),
                version_id=str(ver_id),
                filename=original_filename,
                content_type=content_type,
            )
            return path

        storage_path = await asyncio.get_event_loop().run_in_executor(None, _upload)

        # Update version with real storage path
        ver.storage_path = storage_path
        await self.session.flush()

        # ── Audit record ───────────────────────────────────────────────────────
        await self.audit_repo.append(
            tenant_id=tenant_uuid,
            actor_id=uploader_uuid,
            actor_role="operator",
            action="document.uploaded",
            object_type="document",
            object_id=str(doc_id),
            after_summary={
                "title": document_title,
                "document_type": document_type,
                "product_area": product_area,
                "file_size_bytes": file_size,
                "checksum": checksum,
            },
        )

        # ── Enqueue ingestion pipeline ─────────────────────────────────────────
        try:
            self._enqueue_ingestion_task(
                document_id=str(doc_id),
                version_id=str(ver_id),
                tenant_id=tenant_id,
                storage_path=storage_path,
                content_type=content_type,
                filename=original_filename,
                document_title=document_title,
                document_type=document_type,
                product_area=product_area,
                sensitivity=sensitivity,
            )
            # 文件已经存在了s3上 现在可以调用celery worker 来处理这个文件 这里会调用ingest_document 这个任务 

        except Exception as exc:
            doc.ingestion_status = "failed"
            doc.ingestion_error = str(exc)[:2000]
            await self.session.flush()
            logger.warning(
                "ingestion_task_enqueue_failed",
                document_id=str(doc_id),
                error=str(exc),
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Document ingestion queue is unavailable. Please retry shortly.",
            ) from exc

        logger.info(
            "document_uploaded",
            document_id=str(doc_id),
            title=document_title,
            size_bytes=file_size,
            tenant_id=tenant_id,
        )
        return self._to_response(doc, chunk_count=0)

    @staticmethod
    def _enqueue_ingestion_task(
        *,
        document_id: str,
        version_id: str,
        tenant_id: str,
        storage_path: str,
        content_type: str,
        filename: str,
        document_title: str,
        document_type: str,
        product_area: str,
        sensitivity: str,
    ) -> None:
        from app.celery_client import celery_client

        celery_client.send_task(
            "worker.tasks.ingestion.ingest_document",
            kwargs={
                "document_id": document_id,
                "version_id": version_id,
                "tenant_id": tenant_id,
                "storage_path": storage_path,
                "content_type": content_type,
                "filename": filename,
                "document_title": document_title,
                "document_type": document_type,
                "product_area": product_area,
                "sensitivity": sensitivity,
            },
            queue="ingestion",
        )

    async def attach_case_evidence(
        self,
        case_id: uuid.UUID,
        file: UploadFile,
        uploader_id: str,
        tenant_id: str,
        description: str | None = None,
    ) -> CaseAttachmentResponse:
        """
        Upload a customer-submitted evidence file and attach it to a case.
        Stores in the attachments bucket; creates a CaseAttachment record.
        No ingestion pipeline — attachments are not indexed in the knowledge base.
        """
        tenant_uuid = uuid.UUID(tenant_id)
        uploader_uuid = uuid.UUID(uploader_id)
        attachment_id = uuid.uuid4()
        filename = file.filename or "attachment"
        content_type = file.content_type or "application/octet-stream"

        raw_bytes = await file.read()
        file_size = len(raw_bytes)

        def _upload():
            from app.storage.s3_client import S3Client
            s3 = S3Client()
            path, _ = s3.upload_attachment(
                file_obj=io.BytesIO(raw_bytes),
                tenant_id=tenant_id,
                case_id=str(case_id),
                attachment_id=str(attachment_id),
                filename=filename,
                content_type=content_type,
            )
            return path

        storage_path = await asyncio.get_event_loop().run_in_executor(None, _upload)

        attachment = CaseAttachment(
            attachment_id=attachment_id,
            case_id=case_id,
            tenant_id=tenant_uuid,
            filename=filename,
            storage_path=storage_path,
            content_type=content_type,
            file_size_bytes=file_size,
            description=description,
            uploaded_by=uploader_uuid,
        )
        self.session.add(attachment)
        await self.session.flush()

        logger.info(
            "case_attachment_uploaded",
            attachment_id=str(attachment_id),
            case_id=str(case_id),
            filename=filename,
        )
        return self._attachment_to_response(attachment)

    # ── Private helpers ────────────────────────────────────────────────────────

    def _to_response(self, doc: Document, chunk_count: int = 0) -> DocumentResponse:
        return DocumentResponse(
            document_id=doc.document_id,
            tenant_id=doc.tenant_id,
            title=doc.title,
            document_type=doc.document_type,
            product_area=doc.product_area,
            sensitivity=doc.sensitivity,
            ingestion_status=doc.ingestion_status,
            current_version_id=doc.current_version_id,
            chunk_count=chunk_count,
            uploaded_by=doc.uploaded_by,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
        )

    def _version_to_response(self, v: DocumentVersion) -> DocumentVersionResponse:
        return DocumentVersionResponse(
            version_id=v.version_id,
            document_id=v.document_id,
            version_number=v.version_number,
            storage_path=v.storage_path,
            checksum=v.checksum,
            effective_date=v.effective_date,
            status=v.status,
            created_at=v.created_at,
        )

    def _attachment_to_response(self, a: CaseAttachment) -> CaseAttachmentResponse:
        return CaseAttachmentResponse(
            attachment_id=a.attachment_id,
            case_id=a.case_id,
            filename=a.filename,
            storage_path=a.storage_path,
            content_type=a.content_type,
            description=a.description,
            uploaded_by=a.uploaded_by,
            created_at=a.created_at,
        )
