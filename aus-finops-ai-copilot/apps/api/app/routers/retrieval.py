"""
Retrieval router — evidence search and citation lookup.

Exposes search over the knowledge base for:
- Policy documents
- Product terms
- Historical cases
- Response templates

Used internally by the LangGraph workflow tools AND directly by the frontend
evidence panel (users can manually search evidence).

Authorization: results are always filtered to the caller's tenant and role.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.dependencies import get_current_user, get_retrieval_service, require_roles
from app.schemas.retrieval import (
    RetrievalRequest,
    RetrievalResponse,
    CitationResponse,
)
from app.services.retrieval_service import RetrievalService

router = APIRouter(prefix="/retrieval")


@router.post(
    "/search",
    response_model=RetrievalResponse,
    summary="Hybrid search across knowledge base",
)
async def search_knowledge_base(
    body: RetrievalRequest,
    current_user: Annotated[dict, Depends(require_roles("operator"))],
    retrieval_svc: Annotated[RetrievalService, Depends(get_retrieval_service)],
) -> RetrievalResponse:
    """
    Performs hybrid retrieval (vector + keyword) with reranking.
    Results are filtered by tenant, document type, and sensitivity scope.
    All retrieval calls are logged for audit and evaluation purposes.
    """
    return await retrieval_svc.search(
        query=body.query,
        document_types=body.document_types,
        product_area=body.product_area,
        top_k=body.top_k,
        case_id=body.case_id,
        tenant_id=current_user["tenant_id"],
        user_id=current_user["user_id"],
    )


@router.get(
    "/citations/{case_id}",
    response_model=list[CitationResponse],
    summary="Get citations for a case draft",
)
async def get_case_citations(
    case_id: uuid.UUID,
    current_user: Annotated[dict, Depends(get_current_user)],
    retrieval_svc: Annotated[RetrievalService, Depends(get_retrieval_service)],
    draft_id: uuid.UUID | None = Query(None),
) -> list[CitationResponse]:
    """
    Returns citations used in the AI-generated draft for a given case.
    Each citation includes the source chunk, document reference,
    support type, and verification status.
    """
    return await retrieval_svc.get_citations(
        case_id=case_id,
        draft_id=draft_id,
        tenant_id=current_user["tenant_id"],
    )
