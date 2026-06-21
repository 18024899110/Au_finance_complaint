"""
Document ingestion tasks — full parse → chunk → embed → index pipeline.

Pipeline for each uploaded document:
  1. Download raw file bytes from S3/MinIO
  2. parse_document   — extract structured text (PDF/DOCX/TXT)
  3. chunk_document   — split into metadata-rich, token-bounded chunks
  4. embed_texts      — generate 1536-dim vectors via OpenAI
  5. upsert_chunks    — write Chunk rows to PostgreSQL with pgvector embeddings
  6. update status    — set document.ingestion_status = "indexed"

Each step updates document status so operators can see progress.
Tasks are idempotent: re-running supersedes existing chunks and re-indexes.
"""
import os
import uuid

import structlog
from celery import Task

from worker.celery_app import celery_app

logger = structlog.get_logger(__name__)


# ── Database session (synchronous, for Celery tasks) ─────────────────────────

def _get_sync_session():
    """
    Create a synchronous SQLAlchemy session for Celery tasks.
    Uses psycopg2 driver (not asyncpg) since Celery is sync.
    DATABASE_URL must use postgresql:// (not postgresql+asyncpg://).
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    db_url = os.environ.get("DATABASE_URL", "")
    # Normalize: strip asyncpg driver if present
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")

    if not db_url:
        raise RuntimeError("DATABASE_URL environment variable not set")

    engine = create_engine(db_url, pool_pre_ping=True)
    Session = sessionmaker(bind=engine)
    return Session()


# ── Base task class ───────────────────────────────────────────────────────────

class BaseIngestionTask(Task):
    """Shared error handler: mark document as failed in DB on exception."""

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        document_id = kwargs.get("document_id") or (args[0] if args else "unknown")
        logger.error(
            "ingestion_task_failed",
            task_id=task_id,
            document_id=document_id,
            exc_type=type(exc).__name__,
            exc_msg=str(exc),
        )
        try:
            _mark_document_status(document_id, "failed", error=str(exc))
        except Exception as db_err:
            logger.error("failed_to_mark_document_failed", error=str(db_err))


def _mark_document_status(
    document_id: str,
    status: str,
    error: str | None = None,
    chunk_count: int | None = None,
) -> None:
    """Update document ingestion_status synchronously."""
    session = _get_sync_session()
    try:
        from sqlalchemy import update, text
        from app.models.document import Document

        values = {"ingestion_status": status}
        if error is not None:
            values["ingestion_error"] = error[:2000]  # cap error length

        session.execute(
            update(Document)
            .where(Document.document_id == uuid.UUID(document_id))
            .values(**values)
        )
        session.commit()
    finally:
        session.close()


# ── Main ingestion task ───────────────────────────────────────────────────────

@celery_app.task(
    bind=True,
    base=BaseIngestionTask,
    name="worker.tasks.ingestion.ingest_document",
    max_retries=3,
    default_retry_delay=60,
    soft_time_limit=300,   # 5 min — large documents
    time_limit=360,
)
def ingest_document(
    self,
    document_id: str,
    version_id: str,
    tenant_id: str,
    storage_path: str,
    content_type: str,
    filename: str,
    document_title: str,
    document_type: str,
    product_area: str,
    sensitivity: str = "internal",
    permission_scope: str = "all_roles",
) -> dict:
    """
    Full ingestion pipeline for a single document version.

    Triggered after upload completes.
    All steps are idempotent — safe to re-run after partial failures.

    Returns: {"document_id": ..., "chunk_count": ..., "status": "indexed"}
    """
    logger.info(
        "ingestion_started",
        document_id=document_id,
        version_id=version_id,
        filename=filename,
    )

    try:
        # ── Step 1: Mark as processing ─────────────────────────────────────────
        _mark_document_status(document_id, "processing")

        # ── Step 2: Download from S3/MinIO ─────────────────────────────────────
        from app.storage.s3_client import S3Client
        s3 = S3Client()
        raw_bytes = s3.download_document(storage_path)
        logger.info("ingestion_file_downloaded", document_id=document_id, size=len(raw_bytes))

        # ── Step 3: Parse ──────────────────────────────────────────────────────
        from packages.ingestion.parsers import parse_document
        parsed = parse_document(raw_bytes, content_type=content_type, filename=filename)
        if not parsed.has_content:
            raise ValueError(f"Document {document_id} produced no extractable text")

        logger.info(
            "ingestion_parsed",
            document_id=document_id,
            pages=parsed.page_count,
            sections=len(parsed.sections),
            chars=len(parsed.full_text),
        )

        # ── Step 4: Chunk ──────────────────────────────────────────────────────
        from packages.ingestion.chunker import chunk_document
        openai_api_key = os.environ.get("OPENAI_API_KEY", "")
        max_tokens = int(os.environ.get("CHUNK_SIZE", "800"))
        overlap_tokens = int(os.environ.get("CHUNK_OVERLAP", "100"))

        chunks = chunk_document(
            parsed=parsed,
            document_title=document_title,
            document_type=document_type,
            product_area=product_area,
            sensitivity=sensitivity,
            permission_scope=permission_scope,
            max_tokens=max_tokens,
            overlap_tokens=overlap_tokens,
        )
        # 分块操作 封装在chunker.py 中

        logger.info("ingestion_chunked", document_id=document_id, chunk_count=len(chunks))

        if not chunks:
            raise ValueError(f"Chunking produced 0 chunks for document {document_id}")

        # ── Step 5: Generate embeddings ────────────────────────────────────────
        from packages.ingestion.embedder import EmbeddingClient
        embedder = EmbeddingClient(api_key=openai_api_key)
        texts = [c.content for c in chunks]

        logger.info(
            "ingestion_embedding_start",
            document_id=document_id,
            chunk_count=len(chunks),
        )
        vectors = embedder.embed_texts(
            texts,
            on_progress=lambda done, total: logger.debug(
                "embedding_progress", done=done, total=total
            ),
        )
        # 嵌入操作 封装在embedder.py 中 遍历刚刚的chunks 变为vectors
        logger.info("ingestion_embedded", document_id=document_id, vectors=len(vectors))

        # ── Step 6: Supersede old chunks ───────────────────────────────────────
        session = _get_sync_session()
        try:
            from sqlalchemy import update
            from app.models.chunk import Chunk

            session.execute(
                update(Chunk)
                .where(
                    Chunk.document_id == uuid.UUID(document_id),
                    Chunk.superseded.is_(False),
                )
                .values(superseded=True)
            )
            session.flush()

            # ── Step 7: Upsert new chunks ──────────────────────────────────────
            tenant_uuid = uuid.UUID(tenant_id)
            doc_uuid = uuid.UUID(document_id)
            ver_uuid = uuid.UUID(version_id)

            for chunk, vector in zip(chunks, vectors):
                row = Chunk(
                    tenant_id=tenant_uuid,
                    document_id=doc_uuid,
                    version_id=ver_uuid,
                    content=chunk.content,
                    token_count=chunk.token_count,
                    embedding=vector,
                    document_title=chunk.document_title,
                    document_type=chunk.document_type,
                    product_area=chunk.product_area,
                    section_title=chunk.section_title,
                    section_number=chunk.section_number,
                    page_number=chunk.page_number,
                    sensitivity=chunk.sensitivity,
                    permission_scope=chunk.permission_scope,
                    superseded=False,
                    metadata_=chunk.metadata,
                )
                session.add(row)
            # 插入操作

            # ── Step 8: Update document status ─────────────────────────────────
            from app.models.document import Document
            session.execute(
                update(Document)
                .where(Document.document_id == doc_uuid)
                .values(
                    ingestion_status="indexed",
                    ingestion_error=None,
                    current_version_id=ver_uuid,
                )
            )
            session.commit()
            logger.info(
                "ingestion_complete",
                document_id=document_id,
                chunk_count=len(chunks),
                status="indexed",
            )

        finally:
            session.close()

        return {
            "document_id": document_id,
            "version_id": version_id,
            "chunk_count": len(chunks),
            "status": "indexed",
        }

    except Exception as exc:
        logger.exception("ingestion_failed", document_id=document_id)
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    name="worker.tasks.ingestion.reindex_document",
)
def reindex_document(self, document_id: str, version_id: str, tenant_id: str) -> dict:
    """
    当有文件版本更新的时候 重新触发ingest_document 任务
    Re-index a new version of an existing document.
    Delegates to ingest_document after loading version metadata from DB.
    """
    logger.info("reindex_requested", document_id=document_id, version_id=version_id)

    session = _get_sync_session()
    try:
        from app.models.document import Document, DocumentVersion

        doc = session.get(Document, uuid.UUID(document_id))
        ver = session.get(DocumentVersion, uuid.UUID(version_id))

        if not doc or not ver:
            raise ValueError(f"Document {document_id} or version {version_id} not found")

        ingest_document.delay(
            document_id=document_id,
            version_id=version_id,
            tenant_id=tenant_id,
            storage_path=ver.storage_path,
            content_type=ver.content_type,
            filename=ver.original_filename,
            document_title=doc.title,
            document_type=doc.document_type,
            product_area=doc.product_area,
            sensitivity=doc.sensitivity,
        )
        return {"status": "queued", "document_id": document_id}
    finally:
        session.close()
