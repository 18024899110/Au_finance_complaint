import hashlib
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.security import ActiveConfiguration, ConfigurationVersion
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, has_base_permission
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService


class ConfigurationConflict(ValueError):
    """Compare-and-swap activation lost a concurrent update."""


class ConfigurationService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、key、payload、schema_version、tenant_id。
    # 2. 逻辑：创建新的领域记录，并遵守 ConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 ConfigurationVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create_version(
        self,
        *,
        actor: AuthorizedActor,
        key: str,
        payload: dict[str, object],
        schema_version: str,
        tenant_id: UUID | None = None,
    ) -> ConfigurationVersion:
        self._require_manage(actor, tenant_id)
        if not key or not schema_version:
            raise ValueError("Configuration key and schema version are required")
        current = await self._session.scalar(
            select(ConfigurationVersion.version)
            .where(ConfigurationVersion.tenant_id == tenant_id, ConfigurationVersion.key == key)
            .order_by(ConfigurationVersion.version.desc())
            .limit(1)
        )
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        record = ConfigurationVersion(
            tenant_id=tenant_id,
            key=key,
            version=(current or 0) + 1,
            schema_version=schema_version,
            payload=payload,
            payload_hash=hashlib.sha256(canonical.encode()).hexdigest(),
            created_by=actor.user_id,
        )
        self._session.add(record)
        await self._session.flush()
        await self._audit.record(
            AuditEvent(
                tenant_id=tenant_id,
                actor=actor,
                action="configuration.version_created",
                object_type="configuration_version",
                object_id=str(record.configuration_version_id),
                data_classification="operational",
                before_summary=None,
                after_summary={"key": key, "version": record.version, "status": record.status},
                metadata={"schema_version": schema_version, "payload_hash": record.payload_hash},
            )
        )
        return record

    # 1. 输入：调用方传入的 self、actor、configuration_version_id、expected_projection_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 ActiveConfiguration；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def activate(
        self,
        *,
        actor: AuthorizedActor,
        configuration_version_id: UUID,
        expected_projection_version: int | None,
    ) -> ActiveConfiguration:
        record = await self._session.get(ConfigurationVersion, configuration_version_id)
        if record is None:
            raise LookupError("Configuration version not found")
        self._require_manage(actor, record.tenant_id)
        projection = await self._session.scalar(
            select(ActiveConfiguration)
            .where(
                ActiveConfiguration.tenant_id == record.tenant_id,
                ActiveConfiguration.key == record.key,
            )
            .with_for_update()
        )
        if projection is None:
            if expected_projection_version is not None:
                raise ConfigurationConflict("Configuration projection does not exist")
            projection = ActiveConfiguration(
                tenant_id=record.tenant_id,
                key=record.key,
                configuration_version_id=record.configuration_version_id,
            )
            self._session.add(projection)
        else:
            if expected_projection_version != projection.version:
                raise ConfigurationConflict("Configuration version changed")
            projection.configuration_version_id = record.configuration_version_id
            projection.version += 1
        await self._session.flush()
        await self._audit.record(
            AuditEvent(
                tenant_id=record.tenant_id,
                actor=actor,
                action="configuration.activated",
                object_type="active_configuration",
                object_id=str(projection.active_configuration_id),
                data_classification="operational",
                before_summary=None,
                after_summary={"key": projection.key, "version": projection.version},
                metadata={"configuration_version_id": str(record.configuration_version_id)},
            )
        )
        return projection

    # 1. 输入：调用方传入的 actor、tenant_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ConfigurationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_manage(actor: AuthorizedActor, tenant_id: UUID | None) -> None:
        if tenant_id is not None and tenant_id != actor.tenant_id:
            raise AuthorizationDenied("Cross-tenant configuration is forbidden")
        if not has_base_permission(actor, Permission.TENANT_CONFIG_MANAGE):
            raise AuthorizationDenied("Configuration management permission is required")
