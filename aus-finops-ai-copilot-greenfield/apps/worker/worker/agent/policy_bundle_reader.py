"""Trusted PostgreSQL adapter for Policy Agent retrieval provenance."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.retrieval_bundle import RetrievalBundle
from apps.api.app.repositories.retrieval_bundle_repository import RetrievalBundleRepository
from packages.agents.policy import PolicyBundleProvenance
from packages.schemas.agent_types import TrustedRunContext
from packages.schemas.retrieval_types import RetrievalDomain, RetrievalPurpose


class PostgresPolicyBundleReader:
    """Reads only finalized, issue-bound Bundles in the trusted Run scope.

    The returned object contains references and provenance only. Canonical policy text is
    hydrated later by the Context Builder from the PostgreSQL authority records.
    """

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresPolicyBundleReader 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = RetrievalBundleRepository(session)

    # 1. 输入：调用方传入的 self、context、issue_id、bundle_id。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PostgresPolicyBundleReader 所属的业务约束。
    # 3. 输出：返回签名约定的 PolicyBundleProvenance | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def read_for_issue(
        self,
        *,
        context: TrustedRunContext,
        issue_id: UUID,
        bundle_id: UUID,
    ) -> PolicyBundleProvenance | None:
        row: RetrievalBundle | None = await self._session.scalar(
            select(RetrievalBundle).where(
                RetrievalBundle.bundle_id == bundle_id,
                RetrievalBundle.policy_issue_id == issue_id,
                RetrievalBundle.tenant_id == context.tenant_id,
                RetrievalBundle.case_id == context.case_id,
                RetrievalBundle.run_id == context.run_id,
                RetrievalBundle.turn_id == context.turn_id,
                RetrievalBundle.purpose == RetrievalPurpose.POLICY_ISSUE.value,
                RetrievalBundle.finalized.is_(True),
            )
        )
        if row is None:
            return None

        projection = await self._repository.hydration_projection(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            bundle_id=bundle_id,
        )
        if projection is None:
            return None

        searched_domains = _searched_domains(row.logical_collections)
        return PolicyBundleProvenance(
            issue_id=issue_id,
            bundle=projection.bundle,
            searched_domains=searched_domains,
        )


# 1. 输入：调用方传入的 collections。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 frozenset[RetrievalDomain]；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _searched_domains(collections: dict[str, str]) -> frozenset[RetrievalDomain]:
    """Convert persisted logical routes to strict domain values."""

    domains: set[RetrievalDomain] = set()
    for key in collections:
        try:
            domains.add(RetrievalDomain(key))
        except ValueError as error:
            raise ValueError("Policy Bundle contains an unknown retrieval domain") from error
    if not domains:
        raise ValueError("Policy Bundle must record at least one retrieval domain")
    return frozenset(domains)
