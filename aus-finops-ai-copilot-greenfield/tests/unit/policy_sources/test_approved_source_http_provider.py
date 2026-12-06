from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest

from packages.policy_sources.contracts import (
    ApprovedOfficialSource,
    ConditionalFetchHeaders,
    HttpResponseMetadata,
    OfficialFetchLimits,
    ProtectedConditionalEtag,
)
from packages.policy_sources.http_provider import ApprovedSourceHttpProvider, OfficialFetchRejected


class _Response:
    def __init__(self, *, status: int, headers: tuple[tuple[str, str], ...], chunks: tuple[bytes, ...] = ()) -> None:
        self._metadata = HttpResponseMetadata(status_code=status, headers=headers)
        self._chunks = chunks
        self.closed = False

    @property
    def metadata(self) -> HttpResponseMetadata:
        return self._metadata

    async def aclose(self) -> None:
        self.closed = True

    async def _iterate(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk

    def iter_bytes(self) -> AsyncIterator[bytes]:
        return self._iterate()


class _Requester:
    def __init__(self, *responses: _Response) -> None:
        self._responses = list(responses)
        self.requests = []

    async def send(self, *, request):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        return self._responses.pop(0)


class _Resolver:
    def __init__(self, *answers: tuple[str, ...]) -> None:
        self._answers = list(answers)
        self.hosts: list[str] = []

    async def resolve(self, *, host: str) -> tuple[str, ...]:
        self.hosts.append(host)
        return self._answers.pop(0)


class _Writer:
    def __init__(self) -> None:
        self.reference = uuid4()
        self.chunks: list[bytes] = []
        self.aborted = False

    async def write(self, chunk: bytes) -> None:
        self.chunks.append(chunk)

    async def complete(self) -> UUID:
        return self.reference

    async def abort(self) -> None:
        self.aborted = True


class _Quarantine:
    def __init__(self, writer: _Writer) -> None:
        self.writer = writer
        self.maximum_bytes: int | None = None

    async def open_session(self, *, maximum_bytes: int) -> _Writer:
        self.maximum_bytes = maximum_bytes
        return self.writer


class _EtagProtector:
    def seal(self, *, etag: str) -> ProtectedConditionalEtag:
        return ProtectedConditionalEtag(
            ciphertext="opaque-test-token", key_ref="test-worker-key", fingerprint=f"fingerprint:{etag}"
        )

    def open(self, *, protected: ProtectedConditionalEtag) -> str:
        return "test-etag"


def _source() -> ApprovedOfficialSource:
    return ApprovedOfficialSource(
        source_id=uuid4(),
        config_version="v1",
        https_origin="https://www.asic.gov.au",
        path_prefixes=("/regulatory-resources",),
        entrypoint_url="https://www.asic.gov.au/regulatory-resources/current.pdf",
        expected_content_types=("application/pdf",),
    )


def _limits(*, maximum_bytes: int = 10, redirects: int = 1) -> OfficialFetchLimits:
    return OfficialFetchLimits(
        maximum_bytes=maximum_bytes,
        connect_timeout_ms=100,
        total_timeout_ms=500,
        maximum_redirects=redirects,
    )


@pytest.mark.asyncio
async def test_fetch_pins_public_dns_and_streams_only_to_an_opaque_quarantine_reference() -> None:
    response = _Response(
        status=200,
        headers=(("content-type", "application/pdf"), ("content-length", "5"), ("etag", "v1")),
        chunks=(b"ab", b"cde"),
    )
    requester = _Requester(response)
    resolver = _Resolver(("8.8.8.8",))
    writer = _Writer()
    provider = ApprovedSourceHttpProvider(
        resolver=resolver,
        requester=requester,
        quarantine_sessions=_Quarantine(writer),
        etag_protector=_EtagProtector(),
    )

    result = await provider.fetch(
        approved_source=_source(),
        conditional=ConditionalFetchHeaders(if_none_match='"previous"'),
        limits=_limits(),
    )

    assert result.body_stream_ref == writer.reference
    assert result.etag_fingerprint is not None
    assert result.protected_etag is not None
    assert "v1" not in result.protected_etag.ciphertext
    assert writer.chunks == [b"ab", b"cde"]
    assert requester.requests[0].connect_address == "8.8.8.8"
    assert requester.requests[0].tls_server_name == "www.asic.gov.au"
    assert requester.requests[0].headers == (("if-none-match", '"previous"'),)
    assert response.closed is True


@pytest.mark.asyncio
async def test_fetch_revalidates_and_repins_every_approved_redirect() -> None:
    first = _Response(
        status=302,
        headers=(("location", "/regulatory-resources/new.pdf"), ("content-type", "application/pdf")),
    )
    second = _Response(
        status=200,
        headers=(("content-type", "application/pdf"),),
        chunks=(b"content",),
    )
    requester = _Requester(first, second)
    resolver = _Resolver(("8.8.8.8",), ("1.1.1.1",))
    writer = _Writer()
    provider = ApprovedSourceHttpProvider(
        resolver=resolver,
        requester=requester,
        quarantine_sessions=_Quarantine(writer),
        etag_protector=_EtagProtector(),
    )

    result = await provider.fetch(
        approved_source=_source(), conditional=ConditionalFetchHeaders(), limits=_limits()
    )

    assert result.final_url.endswith("/regulatory-resources/new.pdf")
    assert [request.connect_address for request in requester.requests] == ["8.8.8.8", "1.1.1.1"]
    assert first.closed is True
    assert second.closed is True


@pytest.mark.asyncio
async def test_fetch_fails_before_connecting_when_any_dns_answer_is_not_public() -> None:
    requester = _Requester()
    provider = ApprovedSourceHttpProvider(
        resolver=_Resolver(("8.8.8.8", "127.0.0.1")),
        requester=requester,
        quarantine_sessions=_Quarantine(_Writer()),
        etag_protector=_EtagProtector(),
    )

    with pytest.raises(OfficialFetchRejected, match="dns_non_public"):
        await provider.fetch(
            approved_source=_source(), conditional=ConditionalFetchHeaders(), limits=_limits()
        )

    assert requester.requests == []


@pytest.mark.asyncio
async def test_fetch_aborts_partial_quarantine_object_when_the_stream_exceeds_its_limit() -> None:
    response = _Response(status=200, headers=(("content-type", "application/pdf"),), chunks=(b"123", b"456"))
    writer = _Writer()
    provider = ApprovedSourceHttpProvider(
        resolver=_Resolver(("8.8.8.8",)),
        requester=_Requester(response),
        quarantine_sessions=_Quarantine(writer),
        etag_protector=_EtagProtector(),
    )

    with pytest.raises(OfficialFetchRejected, match="stream_limit"):
        await provider.fetch(
            approved_source=_source(), conditional=ConditionalFetchHeaders(), limits=_limits(maximum_bytes=5)
        )

    assert writer.aborted is True
    assert response.closed is True


@pytest.mark.asyncio
async def test_fetch_rejects_redirects_outside_the_approved_origin() -> None:
    response = _Response(
        status=302,
        headers=(("location", "https://example.com/other.pdf"), ("content-type", "application/pdf")),
    )
    provider = ApprovedSourceHttpProvider(
        resolver=_Resolver(("8.8.8.8",)),
        requester=_Requester(response),
        quarantine_sessions=_Quarantine(_Writer()),
        etag_protector=_EtagProtector(),
    )

    with pytest.raises(OfficialFetchRejected, match="origin_not_approved"):
        await provider.fetch(
            approved_source=_source(), conditional=ConditionalFetchHeaders(), limits=_limits()
        )

    assert response.closed is True


@pytest.mark.asyncio
async def test_not_modified_result_never_opens_quarantine_storage() -> None:
    response = _Response(status=304, headers=(("content-type", "application/pdf"),))
    quarantine = _Quarantine(_Writer())
    provider = ApprovedSourceHttpProvider(
        resolver=_Resolver(("8.8.8.8",)),
        requester=_Requester(response),
        quarantine_sessions=quarantine,
        etag_protector=_EtagProtector(),
    )

    result = await provider.fetch(
        approved_source=_source(), conditional=ConditionalFetchHeaders(), limits=_limits()
    )

    assert result.not_modified is True
    assert quarantine.maximum_bytes is None
