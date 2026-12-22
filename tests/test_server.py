"""Tests for the MCP tools, called through the SDK's in-memory Client with a fake ApiClient."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
import respx
from mcp import Client
from mcp.types import TextContent

from circulation_desk_mcp.api_client import ApiClient, ApiError
from circulation_desk_mcp.server import create_server

pytestmark = pytest.mark.anyio

# The title is non-ASCII to check that non-ASCII text survives the round trip to the model.
PAYLOAD = {
    "items": [
        {"book": {"id": 1, "title": "Zażółć gęślą jaźń"}, "member": {"id": 2, "name": "Ann"}}
    ],
    "total": 1,
    "page": 1,
    "limit": 20,
}


class FakeApi:
    """Stands in for ApiClient: records get() calls and returns a payload or raises an error."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.payload: Any = PAYLOAD
        self.error: ApiError | None = None

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.calls.append((path, params))
        if self.error:
            raise self.error
        return self.payload


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def fake_api() -> FakeApi:
    return FakeApi()


@pytest.fixture
async def client(fake_api: FakeApi) -> AsyncIterator[Client]:
    async with Client(create_server(fake_api)) as mcp_client:  # type: ignore[arg-type]
        yield mcp_client


async def test_tool_is_listed_with_title_annotation_and_bounds(client: Client) -> None:
    tools = (await client.list_tools()).tools

    assert "list_overdue_loans" in [tool.name for tool in tools]
    tool = next(tool for tool in tools if tool.name == "list_overdue_loans")
    assert tool.title == "List overdue loans"
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    properties = tool.input_schema["properties"]
    assert properties["page"]["minimum"] == 1
    assert properties["limit"]["minimum"] == 1
    assert properties["limit"]["maximum"] == 100


async def test_page_and_limit_are_passed_to_api(client: Client, fake_api: FakeApi) -> None:
    await client.call_tool("list_overdue_loans", {"page": 2, "limit": 5})

    assert fake_api.calls == [("/loans/overdue", {"page": 2, "limit": 5})]


async def test_default_page_and_limit(client: Client, fake_api: FakeApi) -> None:
    await client.call_tool("list_overdue_loans", {})

    assert fake_api.calls == [("/loans/overdue", {"page": 1, "limit": 20})]


async def test_result_matches_api_response(client: Client) -> None:
    result = await client.call_tool("list_overdue_loans", {})

    assert not result.is_error
    assert result.structured_content == PAYLOAD
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert json.loads(content.text) == PAYLOAD


async def test_api_error_becomes_tool_error(client: Client, fake_api: FakeApi) -> None:
    fake_api.error = ApiError("Loan not found", status=404)

    result = await client.call_tool("list_overdue_loans", {})

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    # The SDK prefixes the message with "Error executing tool <name>: ".
    assert content.text.endswith("Loan not found")


async def test_limit_over_100_is_rejected_before_api_call(
    client: Client, fake_api: FakeApi
) -> None:
    result = await client.call_tool("list_overdue_loans", {"limit": 500})

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert "limit" in content.text
    assert fake_api.calls == []


@pytest.fixture
async def real_api() -> AsyncIterator[ApiClient]:
    api = ApiClient("http://api.test")
    yield api
    await api.aclose()


async def test_request_reaches_api_through_real_client(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get("http://api.test/loans/overdue").respond(json=PAYLOAD)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("list_overdue_loans", {"page": 2, "limit": 5})

    assert dict(route.calls.last.request.url.params) == {"page": "2", "limit": "5"}
    assert not result.is_error
    assert result.structured_content == PAYLOAD
