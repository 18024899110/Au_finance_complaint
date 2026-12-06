"""Bounded, SSRF-safe orchestration for approved official-source fetches."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from typing import Final

from packages.policy_sources.contracts import (
    ApprovedOfficialSource,
    BoundedQuarantineSessionFactory,
    ConditionalEtagProtector,
    ConditionalFetchHeaders,
    HttpRequester,
    HttpResponseMetadata,
    HttpResponseStream,
    OfficialFetchLimits,
    OfficialFetchResult,
    PinnedHttpRequest,
    PolicySourceProvider,
    ProtectedConditionalEtag,
    PublicDnsResolver,
)
from packages.policy_sources.ssrf_policy import (
    ApprovedFetchTarget,
    PolicySourceAddressRejected,
    PolicySourceUrlRejected,
    require_public_resolution,
    validate_approved_target,
    validate_redirect_target,
)

_REDIRECT_STATUSES: Final = frozenset({301, 302, 303, 307, 308})


class OfficialFetchRejected(ValueError):
    """The approved source did not satisfy deterministic fetch requirements."""


class ApprovedSourceHttpProvider(PolicySourceProvider):
    """Fetch an approved source through pinned transport and opaque quarantine storage.

    The supplied requester is responsible for opening a TLS connection to exactly
    ``PinnedHttpRequest.connect_address`` while validating the certificate for
    ``tls_server_name``. It must not consult ambient proxy configuration.
    """

    # 1. 输入：调用方传入的 self、resolver、requester、quarantine_sessions、etag_protector。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ApprovedSourceHttpProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    def __init__(
        self,
        *,
        resolver: PublicDnsResolver,
        requester: HttpRequester,
        quarantine_sessions: BoundedQuarantineSessionFactory,
        etag_protector: ConditionalEtagProtector,
    ) -> None:
        self._resolver = resolver
        self._requester = requester
        self._quarantine_sessions = quarantine_sessions
        self._etag_protector = etag_protector

    # 1. 输入：调用方传入的 self、approved_source、conditional、limits。
    # 2. 逻辑：从已批准来源获取受控内容，并遵守 ApprovedSourceHttpProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialFetchResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def fetch(
        self,
        *,
        approved_source: ApprovedOfficialSource,
        conditional: ConditionalFetchHeaders,
        limits: OfficialFetchLimits,
    ) -> OfficialFetchResult:
        try:
            return await asyncio.wait_for(
                self._fetch(approved_source=approved_source, conditional=conditional, limits=limits),
                timeout=limits.total_timeout_ms / 1000,
            )
        except TimeoutError as error:
            raise OfficialFetchRejected("official_source_total_timeout") from error

    # 1. 输入：调用方传入的 self、approved_source、conditional、limits。
    # 2. 逻辑：从已批准来源获取受控内容，并遵守 ApprovedSourceHttpProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialFetchResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def _fetch(
        self,
        *,
        approved_source: ApprovedOfficialSource,
        conditional: ConditionalFetchHeaders,
        limits: OfficialFetchLimits,
    ) -> OfficialFetchResult:
        target = _approved_entrypoint(approved_source)
        seen_urls = {target.url}
        redirects = 0
        while True:
            response = await self._send(
                target=target,
                conditional=conditional,
                limits=limits,
            )
            try:
                metadata = response.metadata
                if metadata.status_code in _REDIRECT_STATUSES:
                    target = _redirect_target(
                        response=response,
                        current_target=target,
                        source=approved_source,
                        redirects=redirects,
                        maximum_redirects=limits.maximum_redirects,
                        seen_urls=seen_urls,
                    )
                    redirects += 1
                    continue
                return await self._result_from_response(
                    response=response,
                    target=target,
                    source=approved_source,
                    limits=limits,
                )
            finally:
                await response.aclose()

    # 1. 输入：调用方传入的 self、target、conditional、limits。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ApprovedSourceHttpProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 HttpResponseStream；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def _send(
        self,
        *,
        target: ApprovedFetchTarget,
        conditional: ConditionalFetchHeaders,
        limits: OfficialFetchLimits,
    ) -> HttpResponseStream:
        try:
            addresses = require_public_resolution(await self._resolver.resolve(host=target.host))
        except PolicySourceAddressRejected as error:
            raise OfficialFetchRejected(str(error)) from error
        request = PinnedHttpRequest(
            request_url=target.url,
            connect_address=str(addresses[0]),
            tls_server_name=target.host,
            headers=_conditional_headers(conditional),
            connect_timeout_ms=limits.connect_timeout_ms,
            total_timeout_ms=limits.total_timeout_ms,
        )
        try:
            return await asyncio.wait_for(
                self._requester.send(request=request), timeout=limits.connect_timeout_ms / 1000
            )
        except TimeoutError as error:
            raise OfficialFetchRejected("official_source_connect_timeout") from error

    # 1. 输入：调用方传入的 self、response、target、source、limits。
    # 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 ApprovedSourceHttpProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 OfficialFetchResult；异常场景按调用约定显式失败。
    # 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
    async def _result_from_response(
        self,
        *,
        response: HttpResponseStream,
        target: ApprovedFetchTarget,
        source: ApprovedOfficialSource,
        limits: OfficialFetchLimits,
    ) -> OfficialFetchResult:
        metadata = response.metadata
        headers = _headers(metadata)
        content_type = _content_type(headers)
        protected_etag = _protected_etag(headers.get("etag"), self._etag_protector)
        if metadata.status_code == 304:
            return OfficialFetchResult(
                final_url=target.url,
                status_code=304,
                content_type=content_type,
                body_stream_ref=None,
                not_modified=True,
                content_length=_content_length(headers),
                etag_fingerprint=protected_etag.fingerprint if protected_etag else None,
                protected_etag=protected_etag,
                last_modified=_last_modified(headers.get("last-modified")),
            )
        if metadata.status_code != 200:
            raise OfficialFetchRejected("official_source_unexpected_status")
        if content_type not in source.expected_content_types:
            raise OfficialFetchRejected("official_source_content_type_not_approved")
        declared_size = _content_length(headers)
        if declared_size is not None and declared_size > limits.maximum_bytes:
            raise OfficialFetchRejected("official_source_content_length_exceeded")
        writer = await self._quarantine_sessions.open_session(maximum_bytes=limits.maximum_bytes)
        received = 0
        try:
            async for chunk in response.iter_bytes():
                if not isinstance(chunk, bytes) or not chunk:
                    raise OfficialFetchRejected("official_source_invalid_stream_chunk")
                received += len(chunk)
                if received > limits.maximum_bytes:
                    raise OfficialFetchRejected("official_source_stream_limit_exceeded")
                await writer.write(chunk)
            if received == 0:
                raise OfficialFetchRejected("official_source_empty_response")
            body_stream_ref = await writer.complete()
        except BaseException:
            try:
                await writer.abort()
            except Exception:
                pass
            raise
        return OfficialFetchResult(
            final_url=target.url,
            status_code=200,
            content_type=content_type,
            body_stream_ref=body_stream_ref,
            not_modified=False,
            content_length=declared_size,
            etag_fingerprint=protected_etag.fingerprint if protected_etag else None,
            protected_etag=protected_etag,
            last_modified=_last_modified(headers.get("last-modified")),
        )


# 1. 输入：调用方传入的 source。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ApprovedFetchTarget；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _approved_entrypoint(source: ApprovedOfficialSource) -> ApprovedFetchTarget:
    try:
        return validate_approved_target(
            url=source.entrypoint_url,
            approved_origin=source.https_origin,
            approved_path_prefixes=source.path_prefixes,
        )
    except PolicySourceUrlRejected as error:
        raise OfficialFetchRejected(str(error)) from error


# 1. 输入：调用方传入的 response、current_target、source、redirects、maximum_redirects、seen_urls。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ApprovedFetchTarget；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _redirect_target(
    *,
    response: HttpResponseStream,
    current_target: ApprovedFetchTarget,
    source: ApprovedOfficialSource,
    redirects: int,
    maximum_redirects: int,
    seen_urls: set[str],
) -> ApprovedFetchTarget:
    if redirects >= maximum_redirects:
        raise OfficialFetchRejected("official_source_redirect_limit_exceeded")
    location = _headers(response.metadata).get("location")
    if location is None:
        raise OfficialFetchRejected("official_source_redirect_location_missing")
    try:
        target = validate_redirect_target(
            location=location,
            current_target=current_target,
            approved_origin=source.https_origin,
            approved_path_prefixes=source.path_prefixes,
        )
    except PolicySourceUrlRejected as error:
        raise OfficialFetchRejected(str(error)) from error
    if target.url in seen_urls:
        raise OfficialFetchRejected("official_source_redirect_loop")
    seen_urls.add(target.url)
    return target


# 1. 输入：调用方传入的 conditional。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[tuple[str, str], ...]；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _conditional_headers(conditional: ConditionalFetchHeaders) -> tuple[tuple[str, str], ...]:
    headers: list[tuple[str, str]] = []
    if conditional.if_none_match is not None:
        headers.append(("if-none-match", conditional.if_none_match))
    if conditional.if_modified_since is not None:
        headers.append(
            (
                "if-modified-since",
                format_datetime(conditional.if_modified_since.astimezone(UTC), usegmt=True),
            )
        )
    return tuple(headers)


# 1. 输入：调用方传入的 metadata。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, str]；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _headers(metadata: HttpResponseMetadata) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, value in metadata.headers:
        normalized_name = name.strip().lower()
        normalized_value = value.strip()
        if not normalized_name or not normalized_value or normalized_name in result:
            raise OfficialFetchRejected("official_source_invalid_response_headers")
        result[normalized_name] = normalized_value
    return result


# 1. 输入：调用方传入的 headers。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _content_type(headers: dict[str, str]) -> str:
    value = headers.get("content-type")
    if value is None:
        raise OfficialFetchRejected("official_source_content_type_missing")
    content_type = value.split(";", maxsplit=1)[0].strip().lower()
    if not content_type or "/" not in content_type:
        raise OfficialFetchRejected("official_source_content_type_invalid")
    return content_type


# 1. 输入：调用方传入的 headers。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int | None；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _content_length(headers: dict[str, str]) -> int | None:
    value = headers.get("content-length")
    if value is None:
        return None
    try:
        size = int(value)
    except ValueError as error:
        raise OfficialFetchRejected("official_source_content_length_invalid") from error
    if size < 0:
        raise OfficialFetchRejected("official_source_content_length_invalid")
    return size


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 datetime | None；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _last_modified(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError) as error:
        raise OfficialFetchRejected("official_source_last_modified_invalid") from error
    return parsed.astimezone(UTC)


# 1. 输入：调用方传入的 value、protector。
# 2. 逻辑：执行该函数所属的共享基础能力职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ProtectedConditionalEtag | None；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def _protected_etag(
    value: str | None, protector: ConditionalEtagProtector
) -> ProtectedConditionalEtag | None:
    return protector.seal(etag=value) if value is not None else None
