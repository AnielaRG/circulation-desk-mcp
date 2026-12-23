"""Unit tests for ApiClient; HTTP is mocked at the network boundary with respx."""

import json
from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from circulation_desk_mcp.api_client import ApiClient, ApiError

BASE_URL = "http://api.test"

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client() -> AsyncIterator[ApiClient]:
    api_client = ApiClient(BASE_URL)
    yield api_client
    await api_client.aclose()


async def test_get_drops_none_params(client: ApiClient, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(f"{BASE_URL}/books").respond(json=[])

    await client.get("/books", {"page": 0, "q": None})

    assert dict(route.calls.last.request.url.params) == {"page": "0"}


async def test_get_returns_parsed_json(client: ApiClient, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{BASE_URL}/books/1").respond(json={"id": 1})

    assert await client.get("/books/1") == {"id": 1}


async def test_error_status_raises_api_error(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books/9").respond(404, json={"message": "Book not found"})

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books/9")

    assert str(exc_info.value) == "Book not found"
    assert exc_info.value.status == 404


async def test_validation_error_messages_are_joined(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post(f"{BASE_URL}/loans").respond(
        400, json={"message": ["a must be x", "b must be y"]}
    )

    with pytest.raises(ApiError) as exc_info:
        await client.post("/loans", {})

    assert str(exc_info.value) == "a must be x; b must be y"
    assert exc_info.value.status == 400


async def test_non_json_error_body_falls_back(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").respond(502, text="Bad Gateway")

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert str(exc_info.value) == "API error 502"
    assert exc_info.value.status == 502


async def test_connection_error_raises_not_reachable(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").mock(side_effect=httpx.ConnectError("boom"))

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert f"is not reachable at {BASE_URL}" in str(exc_info.value)
    assert exc_info.value.status is None


async def test_timeout_raises_did_not_respond(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").mock(side_effect=httpx.ReadTimeout("slow"))

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert "did not respond" in str(exc_info.value)
    assert exc_info.value.status is None


async def test_post_sends_json_body(client: ApiClient, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{BASE_URL}/loans").respond(201, json={"id": 7})

    result = await client.post("/loans", {"bookId": 1})

    assert json.loads(route.calls.last.request.content) == {"bookId": 1}
    assert result == {"id": 7}


async def test_error_body_without_message_falls_back(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").respond(500, json={"error": "x"})

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert str(exc_info.value) == "API error 500"
    assert exc_info.value.status == 500


async def test_error_body_not_a_dict_falls_back(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").respond(500, json=["a"])

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert str(exc_info.value) == "API error 500"


async def test_empty_message_list_falls_back(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").respond(400, json={"message": []})

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert str(exc_info.value) == "API error 400"
    assert exc_info.value.status == 400


async def test_empty_success_body_returns_none(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post(f"{BASE_URL}/things/1/action").respond(204)

    assert await client.post("/things/1/action") is None


async def test_non_json_success_body_raises_api_error(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").respond(200, text="<html></html>")

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert "not JSON" in str(exc_info.value)
    assert exc_info.value.status == 200


async def test_unexpected_request_error_raises_generic_api_error(
    client: ApiClient, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{BASE_URL}/books").mock(side_effect=httpx.DecodingError("bad"))

    with pytest.raises(ApiError) as exc_info:
        await client.get("/books")

    assert "failed (DecodingError)" in str(exc_info.value)
    assert exc_info.value.status is None
