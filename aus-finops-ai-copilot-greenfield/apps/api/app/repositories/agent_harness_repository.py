"""Explicit tenant-scoped persistence for reference-only Harness records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import (
    AgentBudgetAccount,
    AgentBudgetEvent,
    AgentContextManifest,
    AgentContextManifestEntry,
    AgentModelInvocation,
    AgentPlanVersion,
    AgentToolInvocation,
    CaseFactCurrentManifest,
    CaseFactScan,
    CaseFactScanSource,
)
from apps.api.app.models.conversation import AgentRun, Case
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from packages.schemas.budget_types import BudgetDimension


class HarnessScopeError(LookupError):
    """The trusted tenant/Case/Run scope cannot be resolved."""


class HarnessConflictError(RuntimeError):
    """A CAS or immutable ledger constraint rejected an operation."""


@dataclass(frozen=True, slots=True)
class BudgetChargeResult:
    account_id: UUID
    version: int
    accepted: bool
    exhausted: bool
    before_value: int
    after_value: int


_BUDGET_COLUMNS = {
    BudgetDimension.MODEL_CALLS: AgentBudgetAccount.model_calls_used,
    BudgetDimension.INPUT_TOKENS: AgentBudgetAccount.input_tokens_used,
    BudgetDimension.OUTPUT_TOKENS: AgentBudgetAccount.output_tokens_used,
    BudgetDimension.TOOL_CALLS: AgentBudgetAccount.tool_calls_used,
    BudgetDimension.GRAPH_NODES: AgentBudgetAccount.graph_nodes_used,
    BudgetDimension.RETRIEVAL_ATTEMPTS: AgentBudgetAccount.retrieval_attempts_used,
    BudgetDimension.DRAFT_REPAIRS: AgentBudgetAccount.draft_repairs_used,
    BudgetDimension.WALL_TIME_MS: AgentBudgetAccount.wall_time_ms_used,
    BudgetDimension.CONTEXT_TOKENS: AgentBudgetAccount.context_tokens_used,
}


class AgentHarnessRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_run(
        self, *, tenant_id: UUID, case_id: UUID, run_id: UUID
    ) -> AgentRun:
        run = await self._session.scalar(
            select(AgentRun)
            .where(
                AgentRun.tenant_id == tenant_id,
                AgentRun.case_id == case_id,
                AgentRun.run_id == run_id,
            )
            .with_for_update()
        )
        if run is None:
            raise HarnessScopeError("Run is not available in the trusted tenant and Case scope")
        return run

    # 1. 输入：调用方传入的 self、tenant_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def next_plan_version(self, *, tenant_id: UUID, run_id: UUID) -> int:
        maximum = await self._session.scalar(
            select(func.max(AgentPlanVersion.plan_version)).where(
                AgentPlanVersion.tenant_id == tenant_id,
                AgentPlanVersion.run_id == run_id,
            )
        )
        return int(maximum or 0) + 1

    # 1. 输入：调用方传入的 self、tenant_id、run_id、plan_id、lock。
    # 2. 逻辑：读取目标记录或配置，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentPlanVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_plan(
        self, *, tenant_id: UUID, run_id: UUID, plan_id: UUID, lock: bool = False
    ) -> AgentPlanVersion | None:
        query = select(AgentPlanVersion).where(
            AgentPlanVersion.tenant_id == tenant_id,
            AgentPlanVersion.run_id == run_id,
            AgentPlanVersion.plan_id == plan_id,
        )
        if lock:
            query = query.with_for_update()
        return cast(AgentPlanVersion | None, await self._session.scalar(query))

    # 1. 输入：调用方传入的 self、plan。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_plan(self, plan: AgentPlanVersion) -> None:
        self._session.add(plan)

    # 1. 输入：调用方传入的 self、tenant_id、run_id、account_id、lock。
    # 2. 逻辑：读取目标记录或配置，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentBudgetAccount | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_budget_account(
        self, *, tenant_id: UUID, run_id: UUID, account_id: UUID | None = None, lock: bool = False
    ) -> AgentBudgetAccount | None:
        query = select(AgentBudgetAccount).where(
            AgentBudgetAccount.tenant_id == tenant_id,
            AgentBudgetAccount.run_id == run_id,
        )
        if account_id is not None:
            query = query.where(AgentBudgetAccount.budget_account_id == account_id)
        if lock:
            query = query.with_for_update()
        return cast(AgentBudgetAccount | None, await self._session.scalar(query))

    # 1. 输入：调用方传入的 self、account。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_budget_account(self, account: AgentBudgetAccount) -> None:
        self._session.add(account)

    # 1. 输入：调用方传入的 self、tenant_id、run_id、call_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentContextManifest | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def context_manifest_for_call(
        self, *, tenant_id: UUID, run_id: UUID, call_id: UUID
    ) -> AgentContextManifest | None:
        return cast(
            AgentContextManifest | None,
            await self._session.scalar(
                select(AgentContextManifest).where(
                    AgentContextManifest.tenant_id == tenant_id,
                    AgentContextManifest.run_id == run_id,
                    AgentContextManifest.call_id == call_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、manifest。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_context_manifest(self, manifest: AgentContextManifest) -> None:
        self._session.add(manifest)

    # 1. 输入：调用方传入的 self、entries。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_context_manifest_entries(self, entries: list[AgentContextManifestEntry]) -> None:
        self._session.add_all(entries)

    # 1. 输入：调用方传入的 self、tenant_id、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentBudgetEvent | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def budget_event_for_operation(
        self, *, tenant_id: UUID, operation_id: UUID
    ) -> AgentBudgetEvent | None:
        return cast(
            AgentBudgetEvent | None,
            await self._session.scalar(
                select(AgentBudgetEvent).where(
                    AgentBudgetEvent.tenant_id == tenant_id,
                    AgentBudgetEvent.operation_id == operation_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、account_id、expected_version、operation_id、dimension、amount、limit、agent_name、node_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 BudgetChargeResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def charge_budget(
        self,
        *,
        tenant_id: UUID,
        account_id: UUID,
        expected_version: int,
        operation_id: UUID,
        dimension: BudgetDimension,
        amount: int,
        limit: int,
        agent_name: str,
        node_id: str,
    ) -> BudgetChargeResult:
        if amount < 1 or limit < 0:
            raise ValueError("budget amount must be positive and limit cannot be negative")
        prior = await self.budget_event_for_operation(tenant_id=tenant_id, operation_id=operation_id)
        if prior is not None:
            account = await self._session.scalar(
                select(AgentBudgetAccount).where(
                    AgentBudgetAccount.tenant_id == tenant_id,
                    AgentBudgetAccount.budget_account_id == account_id,
                )
            )
            if account is None:
                raise HarnessScopeError("Budget account is not available in this tenant")
            return BudgetChargeResult(
                account_id=account_id,
                version=account.version,
                accepted=prior.accepted,
                exhausted=prior.exhausted,
                before_value=prior.before_value,
                after_value=prior.after_value,
            )
        column = _BUDGET_COLUMNS[dimension]
        account = await self._session.scalar(
            select(AgentBudgetAccount)
            .where(
                AgentBudgetAccount.tenant_id == tenant_id,
                AgentBudgetAccount.budget_account_id == account_id,
            )
            .with_for_update()
        )
        if account is None:
            raise HarnessScopeError("Budget account is not available in this tenant")
        before = int(getattr(account, column.key))
        accepted = before + amount <= limit
        if accepted:
            changed = await self._session.execute(
                update(AgentBudgetAccount)
                .where(
                    AgentBudgetAccount.tenant_id == tenant_id,
                    AgentBudgetAccount.budget_account_id == account_id,
                    AgentBudgetAccount.version == expected_version,
                    column == before,
                )
                .values({column.key: column + amount, "version": AgentBudgetAccount.version + 1})
                .returning(AgentBudgetAccount.version)
            )
            next_version = changed.scalar_one_or_none()
            if next_version is None:
                raise HarnessConflictError("Budget account CAS did not match")
            after = before + amount
            version = int(next_version)
        else:
            if account.version != expected_version:
                raise HarnessConflictError("Budget account CAS did not match")
            after = before
            version = account.version
        self._session.add(
            AgentBudgetEvent(
                tenant_id=tenant_id,
                budget_account_id=account_id,
                operation_id=operation_id,
                dimension=dimension.value,
                amount=amount,
                before_value=before,
                after_value=after,
                agent_name=agent_name,
                node_id=node_id,
                accepted=accepted,
                exhausted=not accepted or after >= limit,
            )
        )
        await self._session.flush()
        return BudgetChargeResult(
            account_id=account_id,
            version=version,
            accepted=accepted,
            exhausted=not accepted or after >= limit,
            before_value=before,
            after_value=after,
        )

    # 1. 输入：调用方传入的 self、model、tenant_id、run_id、invocation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentModelInvocation | AgentToolInvocation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def invocation_started(
        self, *, model: bool, tenant_id: UUID, run_id: UUID, invocation_id: UUID
    ) -> AgentModelInvocation | AgentToolInvocation | None:
        entity = AgentModelInvocation if model else AgentToolInvocation
        return cast(
            AgentModelInvocation | AgentToolInvocation | None,
            await self._session.scalar(
                select(entity).where(
                    entity.tenant_id == tenant_id,
                    entity.run_id == run_id,
                    entity.invocation_id == invocation_id,
                    entity.phase == "started",
                )
            ),
        )

    # 1. 输入：调用方传入的 self、model、tenant_id、run_id、invocation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentModelInvocation | AgentToolInvocation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def invocation_finished(
        self, *, model: bool, tenant_id: UUID, run_id: UUID, invocation_id: UUID
    ) -> AgentModelInvocation | AgentToolInvocation | None:
        entity = AgentModelInvocation if model else AgentToolInvocation
        return cast(
            AgentModelInvocation | AgentToolInvocation | None,
            await self._session.scalar(
                select(entity).where(
                    entity.tenant_id == tenant_id,
                    entity.run_id == run_id,
                    entity.invocation_id == invocation_id,
                    entity.phase == "finished",
                )
            ),
        )

    # 1. 输入：调用方传入的 self、record。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_invocation(self, record: AgentModelInvocation | AgentToolInvocation) -> None:
        self._session.add(record)

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Case；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_case(self, *, tenant_id: UUID, case_id: UUID) -> Case:
        case = await self._session.scalar(
            select(Case)
            .where(Case.tenant_id == tenant_id, Case.case_id == case_id)
            .with_for_update()
        )
        if case is None:
            raise HarnessScopeError("Case is not available in this tenant")
        return case

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：按范围列出目标记录，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[tuple[EvidenceSource, EvidenceSourceVersion], ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_current_case_sources(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> tuple[tuple[EvidenceSource, EvidenceSourceVersion], ...]:
        rows = await self._session.execute(
            select(EvidenceSource, EvidenceSourceVersion)
            .join(
                EvidenceSourceVersion,
                EvidenceSourceVersion.source_version_id == EvidenceSource.current_source_version_id,
            )
            .where(
                EvidenceSource.tenant_id == tenant_id,
                EvidenceSource.case_id == case_id,
                EvidenceSource.scope_kind == "tenant",
                EvidenceSource.lifecycle_status == "active",
            )
            .order_by(EvidenceSource.source_id)
        )
        return tuple(rows.tuples())

    # 1. 输入：调用方传入的 self、tenant_id、case_id、run_id、scan_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactScan | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_scan(
        self, *, tenant_id: UUID, case_id: UUID, run_id: UUID, scan_id: UUID
    ) -> CaseFactScan | None:
        scan: CaseFactScan | None = await self._session.scalar(
            select(CaseFactScan).where(
                CaseFactScan.tenant_id == tenant_id,
                CaseFactScan.case_id == case_id,
                CaseFactScan.run_id == run_id,
                CaseFactScan.fact_scan_id == scan_id,
            )
        )
        return scan

    # 1. 输入：调用方传入的 self、tenant_id、scan_id。
    # 2. 逻辑：按范围列出目标记录，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[CaseFactScanSource, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_scan_sources(self, *, tenant_id: UUID, scan_id: UUID) -> tuple[CaseFactScanSource, ...]:
        records = await self._session.scalars(
            select(CaseFactScanSource)
            .where(
                CaseFactScanSource.tenant_id == tenant_id,
                CaseFactScanSource.fact_scan_id == scan_id,
            )
            .order_by(CaseFactScanSource.source_id, CaseFactScanSource.source_version_id)
        )
        return tuple(records.all())

    # 1. 输入：调用方传入的 self、scan、sources。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_scan(self, scan: CaseFactScan, sources: tuple[CaseFactScanSource, ...]) -> None:
        self._session.add(scan)
        self._session.add_all(sources)

    # 1. 输入：调用方传入的 self、tenant_id、case_id、run_id、scan_id、expected_version、field_coverage、covered_source_count、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactScan | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete_scan(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        run_id: UUID,
        scan_id: UUID,
        expected_version: int,
        field_coverage: dict[str, object],
        covered_source_count: int,
        now: datetime,
    ) -> CaseFactScan | None:
        result = await self._session.execute(
            update(CaseFactScan)
            .where(
                CaseFactScan.tenant_id == tenant_id,
                CaseFactScan.case_id == case_id,
                CaseFactScan.run_id == run_id,
                CaseFactScan.fact_scan_id == scan_id,
                CaseFactScan.status == "open",
                CaseFactScan.version == expected_version,
            )
            .values(
                status="completed",
                field_coverage=field_coverage,
                covered_source_count=covered_source_count,
                completed_at=now,
                version=CaseFactScan.version + 1,
            )
            .returning(CaseFactScan)
        )
        return result.scalar_one_or_none()

    # 1. 输入：调用方传入的 self、tenant_id、case_id、run_id、scan_id、expected_version、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactScan | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def cancel_scan(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        run_id: UUID,
        scan_id: UUID,
        expected_version: int,
        now: datetime,
    ) -> CaseFactScan | None:
        """Close an interrupted scan without pretending that coverage completed."""
        result = await self._session.execute(
            update(CaseFactScan)
            .where(
                CaseFactScan.tenant_id == tenant_id,
                CaseFactScan.case_id == case_id,
                CaseFactScan.run_id == run_id,
                CaseFactScan.fact_scan_id == scan_id,
                CaseFactScan.status == "open",
                CaseFactScan.version == expected_version,
            )
            .values(
                status="cancelled",
                completed_at=now,
                version=CaseFactScan.version + 1,
            )
            .returning(CaseFactScan)
        )
        return result.scalar_one_or_none()

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseFactCurrentManifest | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_current_manifest(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> CaseFactCurrentManifest | None:
        return cast(
            CaseFactCurrentManifest | None,
            await self._session.scalar(
                select(CaseFactCurrentManifest)
                .where(
                    CaseFactCurrentManifest.tenant_id == tenant_id,
                    CaseFactCurrentManifest.case_id == case_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、manifest。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 AgentHarnessRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_current_manifest(self, manifest: CaseFactCurrentManifest) -> None:
        self._session.add(manifest)
