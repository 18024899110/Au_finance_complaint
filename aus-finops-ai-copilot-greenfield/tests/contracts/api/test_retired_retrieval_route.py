import httpx
import pytest

from apps.api.app.main import app


@pytest.mark.asyncio
async def test_legacy_generic_search_is_gone_without_reading_the_request_body() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/retrieval/search", content=b"not-valid-json")

    assert response.status_code == 410
    assert response.content == b""
