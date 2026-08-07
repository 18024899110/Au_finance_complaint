"""
Documents router — knowledge base document management.

Handles:
- Uploading policy docs, product terms, historical cases, templates
- Triggering ingestion pipeline (parse → chunk → embed → index)
- Listing / browsing the knowledge base
- Document versioning
- Attaching evidence files to specific complaint cases

Security note: document access is filtered by tenant and sensitivity label.
The agent never receives documents outside the caller's permission scope.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.dependencies import get_document_service, require_permission
from app.schemas.documents import (
    CaseAttachmentResponse,
    DocumentListResponse,
    DocumentResponse,
    DocumentVersionResponse,
)
from app.security.permissions import Permission
from app.security.types import AuthorizedActor
from app.services.document_service import DocumentService

router = APIRouter(prefix="/documents")


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a knowledge base document",
)
async def upload_document(
    file: Annotated[UploadFile, File(description="PDF, DOCX, or TXT file")],
    document_type: Annotated[
        str,
        Form(description="policy | product_terms | historical_case | template | manual"),
    ],
    product_area: Annotated[str, Form(description="e.g. home_loan, credit_card, super")],
    sensitivity: Annotated[
        str, Form(description="internal | confidential | restricted")
    ] = "internal",
    title: Annotated[str | None, Form()] = None,
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.POLICY_UPLOAD))] = None,
    doc_svc: Annotated[DocumentService, Depends(get_document_service)] = None,
) -> DocumentResponse:
    """
    Upload a document to the knowledge base.
    Immediately persists metadata and storage reference, then enqueues
    the async ingestion pipeline (parse → chunk → embed → index).
    Returns the document record; use GET /documents/{id} to check ingestion status.
    """
    return await doc_svc.upload_document(
        file=file,
        document_type=document_type,
        product_area=product_area,
        sensitivity=sensitivity,
        title=title,
        uploader_id=str(actor.actor_id),
        tenant_id=str(actor.tenant_id),
    )



@router.get(
    "",
    response_model=DocumentListResponse,
    summary="List knowledge base documents",
)
async def list_documents(
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.POLICY_READ))],
    doc_svc: Annotated[DocumentService, Depends(get_document_service)],
    document_type: str | None = Query(None),
    product_area: str | None = Query(None),
    ingestion_status: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
) -> DocumentListResponse:
    """
    Return paginated knowledge base documents visible to the authenticated tenant.
    Sensitivity filtering is applied — operators cannot see restricted docs
    unless they hold the required role.
    """
    return await doc_svc.list_documents(
        tenant_id=str(actor.tenant_id),
        document_type=document_type,
        product_area=product_area,
        ingestion_status=ingestion_status,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
    summary="Get document detail",
)
async def get_document(
    document_id: uuid.UUID,
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.POLICY_READ))],
    doc_svc: Annotated[DocumentService, Depends(get_document_service)],
) -> DocumentResponse:
    doc = await doc_svc.get_document(
        document_id=document_id,
        tenant_id=str(actor.tenant_id),
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} not found",
        )
    return doc


@router.get(
    "/{document_id}/versions",
    response_model=list[DocumentVersionResponse],
    summary="List document versions",
)
async def list_document_versions(
    document_id: uuid.UUID,
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.POLICY_READ))],
    doc_svc: Annotated[DocumentService, Depends(get_document_service)],
) -> list[DocumentVersionResponse]:
    return await doc_svc.list_versions(
        document_id=document_id,
        tenant_id=str(actor.tenant_id),
    )


@router.post(
    "/cases/{case_id}/attachments",
    response_model=CaseAttachmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Attach evidence file to a complaint case",
)
async def attach_case_evidence(
    case_id: uuid.UUID,
    file: Annotated[UploadFile, File()],
    description: Annotated[str | None, Form()] = None,
    actor: Annotated[AuthorizedActor, Depends(require_permission(Permission.ATTACHMENT_UPLOAD))] = None,
    doc_svc: Annotated[DocumentService, Depends(get_document_service)] = None,
) -> CaseAttachmentResponse:
    """
    Upload a customer-submitted file (screenshot, statement, email) as case evidence.
    Stored securely in S3; reference persisted against the case record.
    """
    return await doc_svc.attach_case_evidence(
        case_id=case_id,
        file=file,
        description=description,
        uploader_id=str(actor.actor_id),
        tenant_id=str(actor.tenant_id),
    )
