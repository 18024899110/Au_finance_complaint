"""Contract tests for a future HTTP official-source provider.

These tests deliberately do not emulate a network stack. SSRF, TLS, redirect and stream-limit
behaviour belongs in the implementation tests once ``http_provider.py`` exists.
"""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from packages.policy_sources.contracts import (
    ApprovedOfficialSource,
    BoundedQuarantineSessionFactory,
    BoundedQuarantineWriteSession,
    ConditionalFetchHeaders,
    HttpRequester,
    HttpResponseMetadata,
    HttpResponseStream,
    OfficialFetchLimits,
    OfficialFetchResult,
    PinnedHttpRequest,
    PolicySourceProvider,
)


class _FakeQuarantineSession:
    def __init__(self, reference: UUID) -> None:
        self.reference = reference
        self.chunks: list[bytes] = []
        self.aborted = False

    async def write(self, chunk: bytes) -> None:
        self.chunks.append(chunk)

    async def complete(self) -> UUID:
        return self.reference

    async def abort(self) -> None:
        self.aborted = True


class _FakeQuarantineFactory:
    def __init__(self, session: _FakeQuarantineSession) -> None:
        self.session = session
        self.maximum_bytes: int | None = None

    async def open_session(self, *, maximum_bytes: int) -> BoundedQuarantineWriteSession:
        self.maximum_bytes = maximum_bytes
        return self.session


class _FakePolicySourceProvider:
    """A no-network shape check for the provider's restricted interface."""

    async def fetch(
        self,
        *,
        approved_source: ApprovedOfficialSource,
        conditional: ConditionalFetchHeaders,
        limits: OfficialFetchLimits,
    ) -> OfficialFetchResult:
        assert approved_source.https_origin == "https://www.asic.gov.au"
        assert conditional.if_none_match == '"server-etag-v1"'
        assert limits.maximum_bytes == 1024
        return OfficialFetchResult(
            final_url="https://www.asic.gov.au/regulatory-resources/current.pdf",
            status_code=304,
            content_type="application/pdf",
            body_stream_ref=None,
            not_modified=True,
            content_length=None,
            etag_fingerprint="etag-hmac-v1",
            last_modified=datetime(2026, 8, 17, tzinfo=UTC),
        )


class _FakeHttpResponse:
    def __init__(self, *, metadata: HttpResponseMetadata, chunks: tuple[bytes, ...]) -> None:
        self._metadata = metadata
        self._chunks = chunks
        self.closed = False

    @property
    def metadata(self) -> HttpResponseMetadata:
        return self._metadata

    async def aclose(self) -> None:
        self.closed = True

    async def _chunks_iter(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk

    def iter_bytes(self) -> AsyncIterator[bytes]:
        return self._chunks_iter()


class _FakeHttpRequester:
    def __init__(self, response: _FakeHttpResponse) -> None:
        self.response = response
        self.request: PinnedHttpRequest | None = None

    async def send(self, *, request: PinnedHttpRequest) -> HttpResponseStream:
        self.request = request
        return self.response


def _source() -> ApprovedOfficialSource:
    return ApprovedOfficialSource(
        source_id=uuid4(),
        config_version="official-source-v1",
        https_origin="https://www.asic.gov.au",
        path_prefixes=("/regulatory-resources",),
        entrypoint_url="https://www.asic.gov.au/regulatory-resources/current.pdf",
        expected_content_types=("application/pdf",),
    )


def test_provider_contract_has_no_bare_url_parameter() -> None:
    parameters = inspect.signature(PolicySourceProvider.fetch).parameters

    assert tuple(parameters) == ("self", "approved_source", "conditional", "limits")
    assert "url" not in parameters


@pytest.mark.asyncio
async def test_typed_provider_uses_approved_source_and_conditional_metadata_only() -> None:
    provider: PolicySourceProvider = _FakePolicySourceProvider()

    assert isinstance(provider, PolicySourceProvider)
    result = await provider.fetch(
        approved_source=_source(),
        conditional=ConditionalFetchHeaders(if_none_match='"server-etag-v1"'),
        limits=OfficialFetchLimits(
            maximum_bytes=1024,
            connect_timeout_ms=100,
            total_timeout_ms=500,
            maximum_redirects=0,
        ),
    )

    assert result.not_modified is True
    assert result.body_stream_ref is None


@pytest.mark.asyncio
async def test_quarantine_factory_only_exposes_an_opaque_completed_reference() -> None:
    reference = uuid4()
    session = _FakeQuarantineSession(reference)
    factory: BoundedQuarantineSessionFactory = _FakeQuarantineFactory(session)

    assert isinstance(factory, BoundedQuarantineSessionFactory)
    writer = await factory.open_session(maximum_bytes=1024)
    await writer.write(b"untrusted bytes")

    assert await writer.complete() == reference
    assert session.chunks == [b"untrusted bytes"]
    assert factory.maximum_bytes == 1024
    assert not hasattr(writer, "storage_key")


@pytest.mark.asyncio
async def test_transport_contract_streams_bytes_from_a_pinned_internal_request() -> None:
    response = _FakeHttpResponse(
        metadata=HttpResponseMetadata(status_code=200, headers=(("content-type", "application/pdf"),)),
        chunks=(b"safe", b"transport"),
    )
    requester: HttpRequester = _FakeHttpRequester(response)
    request = PinnedHttpRequest(
        request_url="https://www.asic.gov.au/regulatory-resources/current.pdf",
        connect_address="203.0.113.10",
        tls_server_name="www.asic.gov.au",
        headers=(("if-none-match", '"server-etag-v1"'),),
        connect_timeout_ms=100,
        total_timeout_ms=500,
    )

    assert isinstance(requester, HttpRequester)
    stream = await requester.send(request=request)
    assert [chunk async for chunk in stream.iter_bytes()] == [b"safe", b"transport"]
    await stream.aclose()

    assert response.closed is True
    assert requester.request == request


@pytest.mark.parametrize(
    "payload",
    [
        {"https_origin": "http://www.asic.gov.au"},
        {"path_prefixes": ()},
        {"expected_content_types": ()},
        {"unexpected": "field"},
    ],
)
def test_approved_source_contract_rejects_incomplete_or_non_https_shapes(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ApprovedOfficialSource.model_validate(_source().model_dump() | payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"status_code": 304, "not_modified": False, "body_stream_ref": uuid4()},
        {"status_code": 200, "not_modified": True, "body_stream_ref": None},
        {"status_code": 200, "not_modified": False, "body_stream_ref": None},
        {"status_code": 304, "not_modified": True, "body_stream_ref": uuid4()},
    ],
)
def test_fetch_result_contract_prevents_body_and_status_ambiguity(payload: dict[str, object]) -> None:
    base: dict[str, object] = {
        "final_url": "https://www.asic.gov.au/regulatory-resources/current.pdf",
        "status_code": 200,
        "content_type": "application/pdf",
        "body_stream_ref": uuid4(),
        "not_modified": False,
    }

    with pytest.raises(ValidationError):
        OfficialFetchResult.model_validate(base | payload)
