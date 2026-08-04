"""Regression tests for service-layer bug fixes."""
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.schemas.reviews import ReviewActionRequest
from app.services.case_service import CaseService
from app.services.document_service import DocumentService
from app.services.retrieval_service import RetrievalService
from app.services.review_service import ReviewService
from fastapi import HTTPException


def test_workflow_finalise_uses_defined_final_status_variable():
    nodes_source = Path(__file__).parents[3].joinpath("packages/graph/nodes.py").read_text(
        encoding="utf-8"
    )

    assert "fina57l_status" not in nodes_source
    assert 'final_status = "review_required" if state.review_required else "draft_ready"' in nodes_source


class FakeCaseRepository:
    def __init__(self, case):
        self.case = case
        self.saved = []
        self.events = []

    async def get_by_id_and_tenant(self, case_id, tenant_id):
        return self.case

    async def save(self, case):
        self.saved.append(case)
        return case

    async def _append_event(self, **kwargs):
        self.events.append(kwargs)


class FakeWorkflowRunRepository:
    def __init__(self, session):
        self.run = session.run
        session.run_repo = self
        self.status_updates = []

    async def create(self, **kwargs):
        self.create_kwargs = kwargs
        return self.run

    async def update_status(self, run_id, status, current_node=None, error_message=None):
        self.status_updates.append(
            {
                "run_id": run_id,
                "status": status,
                "current_node": current_node,
                "error_message": error_message,
            }
        )
        self.run.status = status
        self.run.error_message = error_message


class FailingCeleryClient:
    def send_task(self, *args, **kwargs):
        raise RuntimeError("broker unavailable")


class RecordingCeleryClient:
    def __init__(self):
        self.calls = []

    def send_task(self, *args, **kwargs):
        self.calls.append((args, kwargs))


@pytest.mark.asyncio
async def test_trigger_workflow_marks_run_failed_when_enqueue_fails(monkeypatch):
    case_id = uuid.uuid4()
    run_id = uuid.uuid4()
    fake_case = SimpleNamespace(case_id=case_id, status="open", current_run_id=None)
    fake_session = SimpleNamespace(run=SimpleNamespace(run_id=run_id, status="queued"))
    svc = CaseService.__new__(CaseService)
    svc.session = fake_session
    svc.case_repo = FakeCaseRepository(fake_case)

    import app.celery_client as celery_client
    import app.repositories.workflow_repository as workflow_repository

    monkeypatch.setattr(workflow_repository, "WorkflowRunRepository", FakeWorkflowRunRepository)
    monkeypatch.setattr(celery_client, "celery_client", FailingCeleryClient())

    with pytest.raises(HTTPException) as exc_info:
        await svc.trigger_workflow(
            case_id=case_id,
            tenant_id="00000000-0000-0000-0000-000000000010",
            actor_id="00000000-0000-0000-0000-000000000001",
        )

    assert exc_info.value.status_code == 503
    assert fake_session.run.status == "failed"
    assert "broker unavailable" in fake_session.run.error_message


def test_document_ingestion_enqueue_uses_api_celery_client(monkeypatch):
    client = RecordingCeleryClient()
    import app.celery_client as celery_client

    monkeypatch.setattr(celery_client, "celery_client", client)

    DocumentService._enqueue_ingestion_task(
        document_id="doc-id",
        version_id="ver-id",
        tenant_id="tenant-id",
        storage_path="tenant-id/doc-id/ver-id/file.pdf",
        content_type="application/pdf",
        filename="file.pdf",
        document_title="File",
        document_type="policy",
        product_area="home_loan",
        sensitivity="internal",
    )

    assert client.calls == [
        (
            ("worker.tasks.ingestion.ingest_document",),
            {
                "kwargs": {
                    "document_id": "doc-id",
                    "version_id": "ver-id",
                    "tenant_id": "tenant-id",
                    "storage_path": "tenant-id/doc-id/ver-id/file.pdf",
                    "content_type": "application/pdf",
                    "filename": "file.pdf",
                    "document_title": "File",
                    "document_type": "policy",
                    "product_area": "home_loan",
                    "sensitivity": "internal",
                },
                "queue": "ingestion",
            },
        )
    ]


def test_retrieval_embedding_without_openai_key_returns_503(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    service = RetrievalService(session=None)

    with pytest.raises(HTTPException) as exc_info:
        service._embed_query_sync("hardship policy")

    assert exc_info.value.status_code == 503
    assert "OPENAI_API_KEY" in exc_info.value.detail


@pytest.mark.asyncio
async def test_review_submit_action_continues_workflow(monkeypatch):
    task = SimpleNamespace(
        task_id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        tenant_id=uuid.UUID("00000000-0000-0000-0000-000000000010"),
        status="pending",
        action=None,
        reviewer_id=None,
        comment=None,
        edited_draft=None,
        risk_flags=[],
        escalation_reason=None,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )

    class FakeReviewRepository:
        async def get_by_id_and_tenant(self, task_id, tenant_id):
            return task

        async def record_action(self, task, action, reviewer_id, comment=None, edited_draft=None):
            task.status = "completed"
            task.action = action
            task.reviewer_id = reviewer_id
            task.comment = comment
            task.edited_draft = edited_draft
            return task

    class FakeAuditRepository:
        async def append(self, **kwargs):
            return None

    calls = []

    class FakeWorkflowService:
        def __init__(self, session):
            self.session = session

        async def continue_run(self, run_id, tenant_id, actor_id):
            calls.append((run_id, tenant_id, actor_id))

    import app.services.review_service as review_service_module

    monkeypatch.setattr(review_service_module, "WorkflowService", FakeWorkflowService, raising=False)

    svc = ReviewService.__new__(ReviewService)
    svc.session = object()
    svc.review_repo = FakeReviewRepository()
    svc.audit_repo = FakeAuditRepository()

    await svc.submit_action(
        task_id=task.task_id,
        tenant_id=str(task.tenant_id),
        reviewer_id="00000000-0000-0000-0000-000000000001",
        payload=ReviewActionRequest(action="approve", comment="looks good"),
    )

    assert calls == [
        (
            task.run_id,
            str(task.tenant_id),
            "00000000-0000-0000-0000-000000000001",
        )
    ]
