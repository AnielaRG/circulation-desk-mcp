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


BOOK_ID = "11111111-1111-4111-8111-111111111111"
MEMBER_ID = "22222222-2222-4222-8222-222222222222"
LOAN_ID = "33333333-3333-4333-8333-333333333333"

# (tool name, arguments, expected API path, expected params as the tool passes them)
TOOL_CASES = [
    ("list_books", {}, "/books", {"page": 1, "limit": 20}),
    ("get_book", {"book_id": BOOK_ID}, f"/books/{BOOK_ID}", None),
    ("get_member", {"member_id": MEMBER_ID}, f"/members/{MEMBER_ID}", None),
    (
        "list_member_loans",
        {"member_id": MEMBER_ID, "status": "overdue", "page": 2, "limit": 5},
        f"/members/{MEMBER_ID}/loans",
        {"status": "overdue", "page": 2, "limit": 5},
    ),
    ("get_loan", {"loan_id": LOAN_ID}, f"/loans/{LOAN_ID}", None),
]
TOOL_IDS = [case[0] for case in TOOL_CASES]
TOOL_TITLES = {
    "list_overdue_loans": "List overdue loans",
    "list_books": "List books",
    "get_book": "Get book",
    "get_member": "Get member",
    "list_member_loans": "List member loans",
    "get_loan": "Get loan",
}


async def test_tools_are_listed_with_titles_and_annotations(client: Client) -> None:
    tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    assert set(tools) == set(TOOL_TITLES)
    for name, title in TOOL_TITLES.items():
        assert tools[name].title == title
        annotations = tools[name].annotations
        assert annotations is not None
        assert annotations.read_only_hint is True
        assert annotations.open_world_hint is False


@pytest.mark.parametrize("name, args, path, params", TOOL_CASES, ids=TOOL_IDS)
async def test_tool_calls_right_path_and_params(
    client: Client,
    fake_api: FakeApi,
    name: str,
    args: dict[str, Any],
    path: str,
    params: dict[str, Any] | None,
) -> None:
    # get_member only returns id and name, so the fake must supply them.
    fake_api.payload = {"id": MEMBER_ID, "name": "Ann"}

    result = await client.call_tool(name, args)

    assert not result.is_error
    assert fake_api.calls == [(path, params)]


@pytest.mark.parametrize("status", ["current", "overdue", "returned"])
async def test_member_loans_accepts_each_status(
    client: Client, fake_api: FakeApi, status: str
) -> None:
    result = await client.call_tool("list_member_loans", {"member_id": MEMBER_ID, "status": status})

    assert not result.is_error
    assert fake_api.calls == [
        (f"/members/{MEMBER_ID}/loans", {"status": status, "page": 1, "limit": 20})
    ]


@pytest.mark.parametrize(
    "name, id_arg",
    [
        ("get_book", "book_id"),
        ("get_member", "member_id"),
        ("list_member_loans", "member_id"),
        ("get_loan", "loan_id"),
    ],
)
async def test_invalid_uuid_is_rejected_before_api_call(
    client: Client, fake_api: FakeApi, name: str, id_arg: str
) -> None:
    result = await client.call_tool(name, {id_arg: "not-a-uuid"})

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert id_arg in content.text
    assert fake_api.calls == []


async def test_invalid_status_is_rejected_before_api_call(
    client: Client, fake_api: FakeApi
) -> None:
    result = await client.call_tool("list_member_loans", {"member_id": MEMBER_ID, "status": "late"})

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert "status" in content.text
    assert fake_api.calls == []


@pytest.mark.parametrize(
    "name, args",
    [(case[0], case[1]) for case in TOOL_CASES],
    ids=TOOL_IDS,
)
async def test_not_found_error_comes_back_as_tool_error(
    client: Client, fake_api: FakeApi, name: str, args: dict[str, Any]
) -> None:
    fake_api.error = ApiError("Nothing with this id", status=404)

    result = await client.call_tool(name, args)

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert content.text.endswith("Nothing with this id")


async def test_get_member_returns_only_documented_fields(client: Client, fake_api: FakeApi) -> None:
    documented = {"id": MEMBER_ID, "name": "Zażółć"}
    fake_api.payload = {
        **documented,
        "createdAt": "2026-01-01T00:00:00Z",
        "email": "ann@example.com",
        "internalNote": "secret-note",
    }

    result = await client.call_tool("get_member", {"member_id": MEMBER_ID})

    assert not result.is_error
    assert result.structured_content == documented
    content = result.content[0]
    assert isinstance(content, TextContent)
    leaked_values = (
        "createdAt",
        "2026-01-01T00:00:00Z",
        "email",
        "ann@example.com",
        "internalNote",
        "secret-note",
    )
    for leaked in leaked_values:
        assert leaked not in content.text


async def test_member_loans_without_status_sends_no_status_param(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(f"http://api.test/members/{MEMBER_ID}/loans").respond(json=PAYLOAD)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("list_member_loans", {"member_id": MEMBER_ID})

    assert not result.is_error
    assert dict(route.calls.last.request.url.params) == {"page": "1", "limit": "20"}
