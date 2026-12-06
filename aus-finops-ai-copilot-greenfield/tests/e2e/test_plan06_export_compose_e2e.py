"""Real HTTP acceptance coverage for the renderer-free Plan 06 export request boundary."""

from __future__ import annotations

import base64
import os
import secrets
import socket
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.export import ExportArtifact, ExportJob
from apps.api.app.models.runtime import RunEvent
from apps.api.app.models.security import AuditLog
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole
from tests.unit.exports.test_export_eligibility import _approved_exportable_draft

pytest_plugins = ("tests.unit.approvals.conftest",)

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = (ROOT / "docker-compose.yml", ROOT / "tests" / "e2e" / "compose.e2e.yml")
COMPOSE_ENVIRONMENT_KEYS = {
    "API_HOST_PORT",
    "APPLICATION_S3_ACCESS_KEY_ID",
    "APPLICATION_S3_BUCKET",
    "APPLICATION_S3_SECRET_ACCESS_KEY",
    "CHECKPOINTER_WORKER_DATABASE_URL",
    "JWT_SECRET",
    "MILVUS_HOST_PORT",
    "MILVUS_ROOT_PASSWORD",
    "MINIO_ROOT_PASSWORD",
    "MINIO_ROOT_USER",
    "OFFICIAL_SYNC_ETAG_FERNET_KEY",
    "OFFICIAL_SYNC_ETAG_KEY_REF",
    "POSTGRES_DB",
    "POSTGRES_HOST_PORT",
    "POSTGRES_PASSWORD",
    "POSTGRES_USER",
    "REDIS_HOST_PORT",
}


@dataclass(frozen=True, slots=True)
class ComposeStack:
    project: str
    environment_file: Path
    api_url: str
    database_url: str
    jwt_secret: str


def _free_port(*, excluded: set[int]) -> int:
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
        if port not in excluded:
            return port


def _compose(stack: ComposeStack, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    command = [
        "docker",
        "compose",
        "--project-name",
        stack.project,
        "--env-file",
        str(stack.environment_file),
    ]
    for compose_file in COMPOSE_FILES:
        command.extend(("--file", str(compose_file)))
    command.extend(args)
    environment = os.environ.copy()
    for key in COMPOSE_ENVIRONMENT_KEYS:
        environment.pop(key, None)
    return subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=check,
        env=environment,
    )


def _write_environment(
    path: Path, *, api_port: int, postgres_port: int, redis_port: int
) -> tuple[str, str]:
    postgres_user = "plan06e2e"
    postgres_password = secrets.token_hex(24)
    postgres_database = "plan06e2e"
    jwt_secret = secrets.token_hex(32)
    values = {
        "POSTGRES_USER": postgres_user,
        "POSTGRES_PASSWORD": postgres_password,
        "POSTGRES_DB": postgres_database,
        "POSTGRES_HOST_PORT": str(postgres_port),
        "REDIS_HOST_PORT": str(redis_port),
        "API_HOST_PORT": str(api_port),
        "JWT_SECRET": jwt_secret,
        "MINIO_ROOT_USER": "plan06e2e",
        "MINIO_ROOT_PASSWORD": secrets.token_hex(24),
        "APPLICATION_S3_ACCESS_KEY_ID": "plan06e2eapp",
        "APPLICATION_S3_SECRET_ACCESS_KEY": secrets.token_hex(24),
        "MILVUS_ROOT_PASSWORD": secrets.token_hex(24),
        "OFFICIAL_SYNC_ETAG_FERNET_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "OFFICIAL_SYNC_ETAG_KEY_REF": "plan06-compose-e2e",
        "CHECKPOINTER_WORKER_DATABASE_URL": "postgresql://unused:unused@postgres:5432/unused",
    }
    path.write_text("\n".join(f"{key}={value}" for key, value in values.items()) + "\n", encoding="ascii")
    return (
        f"postgresql+asyncpg://{postgres_user}:{postgres_password}@127.0.0.1:"
        f"{postgres_port}/{postgres_database}"
    ), jwt_secret


@pytest.fixture
def compose_stack(tmp_path: Path) -> ComposeStack:
    if not shutil_which("docker"):
        pytest.fail("Docker Compose E2E was selected but Docker is unavailable")
    project = f"plan06e2e{uuid4().hex[:12]}"
    environment_file = tmp_path / "compose.env"
    allocated_ports = {8001, 55433, 6380, 9010, 9011, 19531}
    api_port = _free_port(excluded=allocated_ports)
    allocated_ports.add(api_port)
    postgres_port = _free_port(excluded=allocated_ports)
    allocated_ports.add(postgres_port)
    redis_port = _free_port(excluded=allocated_ports)
    database_url, jwt_secret = _write_environment(
        environment_file,
        api_port=api_port,
        postgres_port=postgres_port,
        redis_port=redis_port,
    )
    stack = ComposeStack(
        project=project,
        environment_file=environment_file,
        api_url=f"http://127.0.0.1:{_environment_value(environment_file, 'API_HOST_PORT')}",
        database_url=database_url,
        jwt_secret=jwt_secret,
    )
    try:
        _require_compose_success(stack, "config", "--quiet")
        _require_compose_success(stack, "--profile", "api", "up", "--detach", "--build", "--wait")
        _require_compose_success(
            stack,
            "--profile",
            "api",
            "exec",
            "--no-TTY",
            "api",
            "python",
            "-m",
            "alembic",
            "-c",
            "apps/api/alembic.ini",
            "upgrade",
            "head",
        )
        yield stack
    finally:
        result = _compose(
            stack, "--profile", "api", "down", "--volumes", "--remove-orphans", check=False
        )
        if result.returncode:
            pytest.fail(_command_failure("docker compose down", result))


@pytest.fixture
async def session(compose_stack: ComposeStack):
    engine = create_async_engine(compose_stack.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as value:
            yield value
    finally:
        await engine.dispose()


@pytest.mark.compose_e2e
@pytest.mark.asyncio
async def test_approved_draft_export_request_is_authenticated_idempotent_and_renderer_free(
    compose_stack: ComposeStack,
    session: AsyncSession,
    approval_ready_draft,
    actor_factory,
) -> None:
    unapproved_exporter = await actor_factory(
        tenant_id=approval_ready_draft.tenant_id,
        case_id=approval_ready_draft.case_id,
        role=HumanRole.CASE_HANDLER,
        permissions=(Permission.DRAFT_EXPORT,),
    )
    unapproved_token = _token(
        secret=compose_stack.jwt_secret,
        user_id=unapproved_exporter.user_id,
        tenant_id=approval_ready_draft.tenant_id,
    )
    payload = {"format": "docx", "client_request_id": str(uuid4())}

    async with httpx.AsyncClient(base_url=compose_stack.api_url, timeout=20) as client:
        unauthenticated = await client.post(
            f"/api/v1/drafts/{approval_ready_draft.draft_version_id}/exports", json=payload
        )
        assert unauthenticated.status_code == 401

        unapproved = await client.post(
            f"/api/v1/drafts/{approval_ready_draft.draft_version_id}/exports",
            headers={"Authorization": f"Bearer {unapproved_token}"},
            json=payload,
        )
        assert unapproved.status_code == 403
        assert unapproved.json() == {"detail": "export_not_authorized"}

        await session.rollback()
        assert await session.scalar(select(func.count()).select_from(ExportJob)) == 0
        assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 0

        _, exporter = await _approved_exportable_draft(session, approval_ready_draft, actor_factory)
        assert exporter.user_id is not None
        reader = await actor_factory(
            tenant_id=approval_ready_draft.tenant_id,
            case_id=approval_ready_draft.case_id,
            role=HumanRole.CASE_HANDLER,
            permissions=(Permission.EXPORT_READ,),
        )
        token = _token(
            secret=compose_stack.jwt_secret,
            user_id=exporter.user_id,
            tenant_id=approval_ready_draft.tenant_id,
        )
        headers = {"Authorization": f"Bearer {token}", "X-Correlation-Id": "plan06-compose-e2e"}
        reader_headers = {
            "Authorization": (
                "Bearer "
                + _token(
                    secret=compose_stack.jwt_secret,
                    user_id=reader.user_id,
                    tenant_id=approval_ready_draft.tenant_id,
                )
            )
        }
        request = {"format": "docx", "client_request_id": str(uuid4())}

        created = await client.post(
            f"/api/v1/drafts/{approval_ready_draft.draft_version_id}/exports",
            headers=headers,
            json=request,
        )
        assert created.status_code == 200
        created_body = created.json()
        assert created_body["export"]["status"] == "pending"
        assert created_body["export"]["format"] == "docx"
        export_job_id = UUID(created_body["export"]["export_job_id"])

        replay = await client.post(
            f"/api/v1/drafts/{approval_ready_draft.draft_version_id}/exports",
            headers=headers,
            json=request,
        )
        assert replay.status_code == 200
        assert replay.json() == created_body

        projection = await client.get(f"/api/v1/exports/{export_job_id}", headers=reader_headers)
        assert projection.status_code == 200
        assert projection.json() == {
            "export_job_id": str(export_job_id),
            "draft_version_id": str(approval_ready_draft.draft_version_id),
            "status": "pending",
            "format": "docx",
            "attempt_no": 0,
            "error_code": None,
            "version": 1,
            "created_at": projection.json()["created_at"],
            "updated_at": projection.json()["updated_at"],
        }
        assert "content_hash" not in projection.json()
        assert "approval_decision_id" not in projection.json()

        disabled_download = await client.get("/api/v1/export-downloads/not-a-provider-grant", headers=headers)
        assert disabled_download.status_code == 503
        assert disabled_download.json() == {"detail": "export_download_provider_not_configured"}

    await session.rollback()
    job = await session.get(ExportJob, export_job_id)
    outbox = await session.scalar(select(OutboxEvent).where(OutboxEvent.reference_id == export_job_id))
    audit = await session.scalar(
        select(AuditLog).where(
            AuditLog.object_type == "export_job", AuditLog.object_id == str(export_job_id)
        )
    )
    event = await session.scalar(
        select(RunEvent).where(
            RunEvent.run_id == approval_ready_draft.run_id,
            RunEvent.event_type == "export_queued",
        )
    )
    assert job is not None and job.status == "pending" and job.attempt_no == 0
    assert outbox is not None
    assert outbox.event_type == "draft.export.requested"
    assert outbox.routing_key == "export_render"
    assert audit is not None and audit.action == "draft.export.requested"
    assert event is not None and event.payload == {"export_job_id": str(export_job_id)}
    assert await session.scalar(select(func.count()).select_from(ExportArtifact)) == 0


def _environment_value(path: Path, key: str) -> str:
    prefix = f"{key}="
    for line in path.read_text(encoding="ascii").splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix)
    raise AssertionError(f"Missing Compose environment value: {key}")


def _require_compose_success(stack: ComposeStack, *args: str) -> None:
    result = _compose(stack, *args, check=False)
    if result.returncode:
        pytest.fail(_command_failure("docker compose " + " ".join(args), result))


def _command_failure(command: str, result: subprocess.CompletedProcess[str]) -> str:
    output = "\n".join(part for part in (result.stdout, result.stderr) if part).strip()
    return f"{command} failed with exit code {result.returncode}:\n{output}"


def _token(*, secret: str, user_id: UUID | None, tenant_id: UUID) -> str:
    assert user_id is not None
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": "aus-finops-local",
            "aud": "aus-finops-api",
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "jti": str(uuid4()),
        },
        secret,
        algorithm="HS256",
    )


def shutil_which(program: str) -> str | None:
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / f"{program}.exe"
        if candidate.is_file():
            return str(candidate)
    return None
