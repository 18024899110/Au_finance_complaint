"""Create and complete Case Facts coverage scans with explicit CAS gates."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import (
    CaseFactCurrentManifest,
    CaseFactScan,
    CaseFactScanSource,
)
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.repositories.agent_harness_repository import (
    AgentHarnessRepository,
    HarnessConflictError,
)
from packages.schemas.agent_output_types import FactScanManifest, FactsCoverageResult
from packages.schemas.agent_types import AgentName, TrustedRunContext


class CaseFactScanService:
    """Facts-scan state changes participate in the caller's transaction."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactScanService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = AgentHarnessRepository(session)

    # 1. 输入：调用方传入的 self、context、mode、expected_case_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactScanService 所属的业务约束。
    # 3. 输出：返回签名约定的 FactScanManifest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def open_scan(
        self,
        *,
        context: TrustedRunContext,
        mode: Literal["full", "incremental", "targeted"],
        expected_case_version: int,
    ) -> FactScanManifest:
        self._require_case_facts_context(context)
        await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        case = await self._repository.lock_case(tenant_id=context.tenant_id, case_id=context.case_id)
        if case.version != expected_case_version:
            raise HarnessConflictError("Case version does not match the requested Fact scan")
        sources = await self._repository.list_current_case_sources(
            tenant_id=context.tenant_id, case_id=context.case_id
        )
        manifest_hash = _source_manifest_hash(sources)
        scan = CaseFactScan(
            fact_scan_id=uuid4(),
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            scan_mode=mode,
            expected_case_version=expected_case_version,
            source_manifest_hash=manifest_hash,
            field_coverage={"all_case_fields_scanned": False},
            source_count=len(sources),
            covered_source_count=0,
            status="open",
            configuration_bundle_hash=context.runtime_configuration.bundle_hash,
            version=1,
        )
        scan_sources = tuple(
            CaseFactScanSource(
                tenant_id=context.tenant_id,
                fact_scan_id=scan.fact_scan_id,
                source_id=source.source_id,
                source_version_id=version.source_version_id,
                page_count=version.page_count or 0,
                batch_count=0,
                coverage_status="expected",
            )
            for source, version in sources
        )
        self._repository.add_scan(scan, scan_sources)
        await self._session.flush()
        return _manifest(scan, tuple(item.source_version_id for item in scan_sources))

    # 1. 输入：调用方传入的 self、context、scan_id、expected_version、coverage。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactScanService 所属的业务约束。
    # 3. 输出：返回签名约定的 FactScanManifest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def complete_scan(
        self,
        *,
        context: TrustedRunContext,
        scan_id: UUID,
        expected_version: int,
        coverage: FactsCoverageResult,
    ) -> FactScanManifest:
        self._require_case_facts_context(context)
        if coverage.scan_id != scan_id:
            raise HarnessConflictError("Facts coverage belongs to another scan")
        await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        scan = await self._repository.get_scan(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            scan_id=scan_id,
        )
        if scan is None:
            raise HarnessConflictError("Fact scan is unavailable in the trusted Run scope")
        if scan.scan_mode != coverage.mode or scan.source_manifest_hash != coverage.source_manifest_hash:
            raise HarnessConflictError("Facts coverage does not match the opened scan manifest")
        case = await self._repository.lock_case(tenant_id=context.tenant_id, case_id=context.case_id)
        if case.version != scan.expected_case_version:
            raise HarnessConflictError("Case changed while the Fact scan was in progress")
        current_sources = await self._repository.list_current_case_sources(
            tenant_id=context.tenant_id, case_id=context.case_id
        )
        if _source_manifest_hash(current_sources) != scan.source_manifest_hash:
            raise HarnessConflictError("Case sources changed while the Fact scan was in progress")
        expected = await self._repository.list_scan_sources(
            tenant_id=context.tenant_id, scan_id=scan.fact_scan_id
        )
        expected_versions = {item.source_version_id for item in expected}
        scanned_versions = set(coverage.scanned_source_version_ids)
        if not scanned_versions.issubset(expected_versions):
            raise HarnessConflictError("Facts coverage includes a source outside the scan manifest")
        if scan.scan_mode == "full" and (
            not coverage.all_case_fields_scanned
            or coverage.missing_source_version_ids
            or scanned_versions != expected_versions
        ):
            raise HarnessConflictError("Full Fact scans require all Case fields and every current source")
        now = datetime.now().astimezone()
        completed = await self._repository.complete_scan(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            scan_id=scan.fact_scan_id,
            expected_version=expected_version,
            field_coverage={
                "all_case_fields_scanned": coverage.all_case_fields_scanned,
                "scanned_source_version_ids": sorted(str(value) for value in scanned_versions),
                "missing_source_version_ids": sorted(
                    str(value) for value in coverage.missing_source_version_ids
                ),
                "gap_codes": sorted(coverage.gap_codes),
            },
            covered_source_count=len(scanned_versions),
            now=now,
        )
        if completed is None:
            raise HarnessConflictError("Fact scan completion CAS did not match")
        if completed.scan_mode == "full":
            await self._advance_current_manifest(scan=completed)
        await self._session.flush()
        return _manifest(completed, tuple(item.source_version_id for item in expected))

    # 1. 输入：调用方传入的 self、context、scan_id、expected_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactScanService 所属的业务约束。
    # 3. 输出：返回签名约定的 FactScanManifest；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def cancel_scan(
        self,
        *,
        context: TrustedRunContext,
        scan_id: UUID,
        expected_version: int,
    ) -> FactScanManifest:
        """Cancel only the still-open scan owned by this Run using a version CAS."""
        self._require_case_facts_context(context)
        await self._repository.lock_run(
            tenant_id=context.tenant_id, case_id=context.case_id, run_id=context.run_id
        )
        scan = await self._repository.get_scan(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            scan_id=scan_id,
        )
        if scan is None:
            raise HarnessConflictError("Fact scan is unavailable in the trusted Run scope")
        sources = await self._repository.list_scan_sources(
            tenant_id=context.tenant_id, scan_id=scan_id
        )
        cancelled = await self._repository.cancel_scan(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            run_id=context.run_id,
            scan_id=scan_id,
            expected_version=expected_version,
            now=datetime.now().astimezone(),
        )
        if cancelled is None:
            raise HarnessConflictError("Fact scan cancellation CAS did not match")
        await self._session.flush()
        return _manifest(cancelled, tuple(item.source_version_id for item in sources))

    # 1. 输入：调用方传入的 self、scan。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseFactScanService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _advance_current_manifest(self, *, scan: CaseFactScan) -> None:
        current = await self._repository.lock_current_manifest(
            tenant_id=scan.tenant_id, case_id=scan.case_id
        )
        if current is None:
            self._repository.add_current_manifest(
                CaseFactCurrentManifest(
                    tenant_id=scan.tenant_id,
                    case_id=scan.case_id,
                    fact_scan_id=scan.fact_scan_id,
                    source_manifest_hash=scan.source_manifest_hash,
                    version=1,
                )
            )
            return
        result = cast(
            CursorResult[Any],
            await self._session.execute(
                update(CaseFactCurrentManifest)
                .where(
                    CaseFactCurrentManifest.current_manifest_id == current.current_manifest_id,
                    CaseFactCurrentManifest.version == current.version,
                )
                .values(
                    fact_scan_id=scan.fact_scan_id,
                    source_manifest_hash=scan.source_manifest_hash,
                    version=CaseFactCurrentManifest.version + 1,
                    updated_at=datetime.now().astimezone(),
                )
            ),
        )
        if result.rowcount != 1:
            raise HarnessConflictError("current Fact manifest CAS did not match")

    # 1. 输入：调用方传入的 context。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 CaseFactScanService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_case_facts_context(context: TrustedRunContext) -> None:
        if context.agent is not AgentName.CASE_FACTS:
            raise ValueError("only Case Facts may create or complete Fact scans")


# 1. 输入：调用方传入的 sources。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _source_manifest_hash(
    sources: tuple[tuple[EvidenceSource, EvidenceSourceVersion], ...],
) -> str:
    payload = [
        {"source_id": str(source.source_id), "source_version_id": str(version.source_version_id)}
        for source, version in sources
    ]
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 scan、source_version_ids。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FactScanManifest；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _manifest(scan: CaseFactScan, source_version_ids: tuple[UUID, ...]) -> FactScanManifest:
    return FactScanManifest(
        scan_id=scan.fact_scan_id,
        tenant_id=scan.tenant_id,
        case_id=scan.case_id,
        run_id=scan.run_id,
        mode=cast(Literal["full", "incremental", "targeted"], scan.scan_mode),
        case_version=scan.expected_case_version,
        source_version_ids=source_version_ids,
        source_manifest_hash=scan.source_manifest_hash,
        status=cast(Literal["open", "processing", "completed", "failed", "cancelled"], scan.status),
        version=scan.version,
    )
