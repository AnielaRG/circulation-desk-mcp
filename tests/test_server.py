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

EXTRA_MEMBER_FIELDS = {
    "createdAt": "2026-01-01T00:00:00Z",
    "email": "ann@example.com",
    "internalNote": "secret-note",
}
LEAKED_VALUES = (
    "createdAt",
    "2026-01-01T00:00:00Z",
    "email",
    "ann@example.com",
    "internalNote",
    "secret-note",
)


class FakeApi:
    """Stands in for ApiClient: records get() and post() calls, returns a payload or raises."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.posts: list[tuple[str, dict[str, Any] | None]] = []
        self.payload: Any = PAYLOAD
        self.error: ApiError | None = None

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.calls.append((path, params))
        if self.error:
            raise self.error
        return self.payload

    async def post(self, path: str, json: dict[str, Any] | None = None) -> Any:
        self.posts.append((path, json))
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


async def test_client_receives_server_instructions(client: Client) -> None:
    assert client.instructions


async def test_overdue_loans_declares_page_and_limit_bounds(client: Client) -> None:
    tools = (await client.list_tools()).tools

    tool = next(tool for tool in tools if tool.name == "list_overdue_loans")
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


async def test_overdue_loans_drops_extra_member_fields_and_keeps_the_rest(
    client: Client, fake_api: FakeApi
) -> None:
    loan = {
        "id": "loan-1",
        "book": {"id": 1, "title": "Zażółć gęślą jaźń"},
        "dueAt": "2026-02-01T00:00:00Z",
    }
    fake_api.payload = {
        "items": [{**loan, "member": {"id": 2, "name": "Ann", **EXTRA_MEMBER_FIELDS}}],
        "total": 1,
        "page": 1,
        "limit": 20,
    }

    result = await client.call_tool("list_overdue_loans", {})

    assert not result.is_error
    assert result.structured_content == {
        "items": [{**loan, "member": {"id": 2, "name": "Ann"}}],
        "total": 1,
        "page": 1,
        "limit": 20,
    }
    content = result.content[0]
    assert isinstance(content, TextContent)
    for leaked in LEAKED_VALUES:
        assert leaked not in content.text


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
    ("list_overdue_loans", {}, "/loans/overdue", {"page": 1, "limit": 20}),
    (
        "list_books",
        {},
        "/books",
        {"search": None, "sort": "title", "order": "asc", "page": 1, "limit": 20},
    ),
    ("get_book", {"book_id": BOOK_ID}, f"/books/{BOOK_ID}", None),
    (
        "list_book_copies",
        {"book_id": BOOK_ID, "page": 2, "limit": 5},
        f"/books/{BOOK_ID}/copies",
        {"page": 2, "limit": 5},
    ),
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
# tool name -> (title, read_only_hint, destructive_hint, idempotent_hint)
TOOL_ANNOTATIONS = {
    "list_overdue_loans": ("List overdue loans", True, None, None),
    "list_books": ("List books", True, None, None),
    "get_book": ("Get book", True, None, None),
    "list_book_copies": ("List book copies", True, None, None),
    "get_member": ("Get member", True, None, None),
    "find_members": ("Find members", True, None, None),
    "list_member_loans": ("List member loans", True, None, None),
    "get_loan": ("Get loan", True, None, None),
    "borrow_book": ("Borrow book", False, False, False),
    "return_loan": ("Return loan", False, True, False),
}


async def test_tools_are_listed_with_titles_and_annotations(client: Client) -> None:
    tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    assert set(tools) == set(TOOL_ANNOTATIONS)
    for name, (title, read_only, destructive, idempotent) in TOOL_ANNOTATIONS.items():
        assert tools[name].title == title
        annotations = tools[name].annotations
        assert annotations is not None
        assert annotations.read_only_hint is read_only
        assert annotations.destructive_hint is destructive
        assert annotations.idempotent_hint is idempotent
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
    # get_member only returns id, name and cardNumber, so the fake must supply them;
    # list_overdue_loans needs a list of items.
    fake_api.payload = {"id": MEMBER_ID, "name": "Ann", "cardNumber": "M-000001", "items": []}

    result = await client.call_tool(name, args)

    assert not result.is_error
    assert fake_api.calls == [(path, params)]
    # Every tool in TOOL_CASES is read-only, so none may write.
    assert fake_api.posts == []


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
        ("list_book_copies", "book_id"),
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
    documented = {"id": MEMBER_ID, "name": "Zażółć", "cardNumber": "M-000001"}
    fake_api.payload = {**documented, **EXTRA_MEMBER_FIELDS}

    result = await client.call_tool("get_member", {"member_id": MEMBER_ID})

    assert not result.is_error
    assert result.structured_content == documented
    content = result.content[0]
    assert isinstance(content, TextContent)
    for leaked in LEAKED_VALUES:
        assert leaked not in content.text


async def test_find_members_sends_search_page_and_limit(client: Client, fake_api: FakeApi) -> None:
    fake_api.payload = {"items": [], "total": 0, "page": 2, "limit": 5}

    result = await client.call_tool("find_members", {"search": "ann", "page": 2, "limit": 5})

    assert not result.is_error
    assert fake_api.calls == [("/members", {"search": "ann", "page": 2, "limit": 5})]
    assert fake_api.posts == []


async def test_find_members_sends_request_through_real_client(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    payload = {"items": [], "total": 0, "page": 1, "limit": 20}
    route = respx_mock.get("http://api.test/members").respond(json=payload)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("find_members", {"search": "zażółć ann"})

    assert not result.is_error
    assert dict(route.calls.last.request.url.params) == {
        "search": "zażółć ann",
        "page": "1",
        "limit": "20",
    }


async def test_find_members_returns_only_documented_fields(
    client: Client, fake_api: FakeApi
) -> None:
    member = {"id": MEMBER_ID, "name": "Zażółć", "cardNumber": "M-000001"}
    fake_api.payload = {
        "items": [{**member, **EXTRA_MEMBER_FIELDS}],
        "total": 1,
        "page": 1,
        "limit": 20,
        "debug": "secret-debug",
    }

    result = await client.call_tool("find_members", {"search": "zażółć"})

    assert not result.is_error
    assert result.structured_content == {"items": [member], "total": 1, "page": 1, "limit": 20}
    content = result.content[0]
    assert isinstance(content, TextContent)
    for leaked in (*LEAKED_VALUES, "debug", "secret-debug"):
        assert leaked not in content.text


async def test_find_members_returns_same_name_members_with_card_numbers(
    client: Client, fake_api: FakeApi
) -> None:
    other_id = "44444444-4444-4444-8444-444444444444"
    members = [
        {"id": MEMBER_ID, "name": "Jan Kowalski", "cardNumber": "M-000001"},
        {"id": other_id, "name": "Jan Kowalski", "cardNumber": "M-000002"},
    ]
    fake_api.payload = {"items": members, "total": 2, "page": 1, "limit": 20}

    result = await client.call_tool("find_members", {"search": "jan kowalski"})

    assert not result.is_error
    assert result.structured_content == fake_api.payload


async def test_find_members_api_error_becomes_tool_error(client: Client, fake_api: FakeApi) -> None:
    fake_api.error = ApiError("Search is too vague", status=400)

    result = await client.call_tool("find_members", {"search": "a"})

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert content.text.endswith("Search is too vague")


@pytest.mark.parametrize(
    "args",
    [{}, {"search": ""}, {"search": "a" * 101}],
    ids=["missing", "empty", "too-long"],
)
async def test_find_members_invalid_search_is_rejected_before_api_call(
    client: Client, fake_api: FakeApi, args: dict[str, Any]
) -> None:
    result = await client.call_tool("find_members", args)

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert "search" in content.text
    assert fake_api.calls == []


async def test_member_loans_without_status_sends_no_status_param(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(f"http://api.test/members/{MEMBER_ID}/loans").respond(json=PAYLOAD)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("list_member_loans", {"member_id": MEMBER_ID})

    assert not result.is_error
    assert dict(route.calls.last.request.url.params) == {"page": "1", "limit": "20"}


async def test_list_books_sends_all_parameters(client: Client, fake_api: FakeApi) -> None:
    result = await client.call_tool(
        "list_books",
        {"search": "lalka", "sort": "publishedYear", "order": "desc", "page": 2, "limit": 5},
    )

    assert not result.is_error
    assert fake_api.calls == [
        (
            "/books",
            {"search": "lalka", "sort": "publishedYear", "order": "desc", "page": 2, "limit": 5},
        )
    ]
    assert fake_api.posts == []


async def test_list_books_without_search_sends_no_search_param(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get("http://api.test/books").respond(json=PAYLOAD)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("list_books", {})

    assert not result.is_error
    assert dict(route.calls.last.request.url.params) == {
        "sort": "title",
        "order": "asc",
        "page": "1",
        "limit": "20",
    }


async def test_list_books_sends_search_through_real_client(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get("http://api.test/books").respond(json=PAYLOAD)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("list_books", {"search": "zażółć lem"})

    assert not result.is_error
    assert dict(route.calls.last.request.url.params) == {
        "search": "zażółć lem",
        "sort": "title",
        "order": "asc",
        "page": "1",
        "limit": "20",
    }


@pytest.mark.parametrize(
    "args, rejected",
    [
        ({"search": ""}, "search"),
        ({"search": "a" * 101}, "search"),
        ({"sort": "isbn"}, "sort"),
        ({"order": "up"}, "order"),
    ],
    ids=["empty-search", "too-long-search", "unknown-sort", "unknown-order"],
)
async def test_list_books_invalid_input_is_rejected_before_api_call(
    client: Client, fake_api: FakeApi, args: dict[str, Any], rejected: str
) -> None:
    result = await client.call_tool("list_books", args)

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert rejected in content.text
    assert fake_api.calls == []


@pytest.mark.parametrize(
    "name, args",
    [
        ("list_books", {}),
        ("find_members", {"search": "ann"}),
        ("list_member_loans", {"member_id": MEMBER_ID}),
        ("list_overdue_loans", {}),
    ],
)
async def test_page_over_the_api_limit_is_rejected_before_api_call(
    client: Client, fake_api: FakeApi, name: str, args: dict[str, Any]
) -> None:
    result = await client.call_tool(name, {**args, "page": 1_000_001})

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert "page" in content.text
    assert fake_api.calls == []


async def test_list_books_returns_copy_counts(client: Client, fake_api: FakeApi) -> None:
    book = {
        "id": BOOK_ID,
        "isbn": "9788373271890",
        "title": "Lalka",
        "author": "Bolesław Prus",
        "publishedYear": None,
        "totalCopies": 3,
        "availableCopies": 0,
    }
    fake_api.payload = {"items": [book], "total": 1, "page": 1, "limit": 20}

    result = await client.call_tool("list_books", {"search": "lalka"})

    assert not result.is_error
    assert result.structured_content == fake_api.payload
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert json.loads(content.text)["items"][0]["availableCopies"] == 0
    assert json.loads(content.text)["items"][0]["totalCopies"] == 3


async def test_get_book_returns_copy_counts(client: Client, fake_api: FakeApi) -> None:
    fake_api.payload = {"id": BOOK_ID, "title": "Lalka", "totalCopies": 3, "availableCopies": 1}

    result = await client.call_tool("get_book", {"book_id": BOOK_ID})

    assert not result.is_error
    assert result.structured_content == fake_api.payload


async def test_list_books_passes_overdue_copies_and_next_due_at_through(
    client: Client, fake_api: FakeApi
) -> None:
    books = [
        {"id": BOOK_ID, "overdueCopies": 1, "nextDueAt": "2026-02-01T00:00:00Z"},
        {"id": MEMBER_ID, "overdueCopies": 2, "nextDueAt": None},
    ]
    fake_api.payload = {"items": books, "total": 2, "page": 1, "limit": 20}

    result = await client.call_tool("list_books", {})

    assert not result.is_error
    assert result.structured_content == fake_api.payload
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert json.loads(content.text) == fake_api.payload


@pytest.mark.parametrize("next_due_at", ["2026-02-01T00:00:00Z", None])
async def test_get_book_passes_overdue_copies_and_next_due_at_through(
    client: Client, fake_api: FakeApi, next_due_at: str | None
) -> None:
    fake_api.payload = {
        "id": BOOK_ID,
        "totalCopies": 3,
        "availableCopies": 0,
        "overdueCopies": 1,
        "nextDueAt": next_due_at,
    }

    result = await client.call_tool("get_book", {"book_id": BOOK_ID})

    assert not result.is_error
    assert result.structured_content == fake_api.payload
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert json.loads(content.text) == fake_api.payload


async def test_list_book_copies_returns_free_current_and_overdue_copies(
    client: Client, fake_api: FakeApi
) -> None:
    copies = [
        {"id": "c-1", "inventoryNumber": "C-000001", "loan": None},
        {
            "id": "c-2",
            "inventoryNumber": "C-000002",
            "loan": {"id": "l-1", "dueAt": "2026-03-01T00:00:00Z", "status": "current"},
        },
        {
            "id": "c-3",
            "inventoryNumber": "C-000003",
            "loan": {"id": "l-2", "dueAt": "2026-01-01T00:00:00Z", "status": "overdue"},
        },
    ]
    fake_api.payload = {"items": copies, "total": 3, "page": 1, "limit": 20}

    result = await client.call_tool("list_book_copies", {"book_id": BOOK_ID})

    assert not result.is_error
    assert result.structured_content == fake_api.payload
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert json.loads(content.text) == fake_api.payload


COPY_ID = "14c0a7e1-4e78-4e35-9aa3-f9e5de2c6d3a"
LOAN = {
    "id": LOAN_ID,
    "bookId": BOOK_ID,
    "memberId": MEMBER_ID,
    "copy": {"id": COPY_ID, "inventoryNumber": "C-000042"},
    "loanedAt": "2026-01-01T00:00:00Z",
    "dueAt": "2026-01-15T00:00:00Z",
    "returnedAt": None,
}
BORROW_ARGS = {"book_id": BOOK_ID, "member_id": MEMBER_ID}
BORROW_BODY = {"bookId": BOOK_ID, "memberId": MEMBER_ID}


async def test_borrow_book_posts_new_loan(client: Client, fake_api: FakeApi) -> None:
    fake_api.payload = LOAN

    result = await client.call_tool("borrow_book", BORROW_ARGS)

    assert not result.is_error
    assert fake_api.posts == [("/loans", BORROW_BODY)]
    assert result.structured_content == LOAN


async def test_return_loan_posts_without_body(client: Client, fake_api: FakeApi) -> None:
    fake_api.payload = {**LOAN, "returnedAt": "2026-01-10T00:00:00Z"}

    result = await client.call_tool("return_loan", {"loan_id": LOAN_ID})

    assert not result.is_error
    assert fake_api.posts == [(f"/loans/{LOAN_ID}/return", None)]
    assert result.structured_content == fake_api.payload


@pytest.mark.parametrize(
    "name, args, status, message",
    [
        ("borrow_book", BORROW_ARGS, 409, "No copy of this book is available"),
        ("borrow_book", BORROW_ARGS, 409, "Member already has a copy of this book"),
        ("borrow_book", BORROW_ARGS, 409, "Member has an overdue loan"),
        ("borrow_book", BORROW_ARGS, 404, "Book not found"),
        ("borrow_book", BORROW_ARGS, 404, "Member not found"),
        ("return_loan", {"loan_id": LOAN_ID}, 409, "Loan is already returned"),
        ("return_loan", {"loan_id": LOAN_ID}, 404, "Loan not found"),
    ],
    ids=[
        "borrow_book-409-no-free-copy",
        "borrow_book-409-member-has-copy",
        "borrow_book-409-member-has-overdue-loan",
        "borrow_book-404-book",
        "borrow_book-404-member",
        "return_loan-409-already-returned",
        "return_loan-404-loan",
    ],
)
async def test_write_tool_api_error_becomes_tool_error(
    client: Client,
    fake_api: FakeApi,
    name: str,
    args: dict[str, Any],
    status: int,
    message: str,
) -> None:
    fake_api.error = ApiError(message, status=status)

    result = await client.call_tool(name, args)

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert content.text.endswith(message)


@pytest.mark.parametrize(
    "name, args, id_arg",
    [
        ("borrow_book", {"book_id": "not-a-uuid", "member_id": MEMBER_ID}, "book_id"),
        ("borrow_book", {"book_id": BOOK_ID, "member_id": "not-a-uuid"}, "member_id"),
        ("return_loan", {"loan_id": "not-a-uuid"}, "loan_id"),
    ],
    ids=["borrow_book-book_id", "borrow_book-member_id", "return_loan-loan_id"],
)
async def test_write_tool_invalid_uuid_is_rejected_before_api_call(
    client: Client, fake_api: FakeApi, name: str, args: dict[str, Any], id_arg: str
) -> None:
    result = await client.call_tool(name, args)

    assert result.is_error
    content = result.content[0]
    assert isinstance(content, TextContent)
    assert id_arg in content.text
    assert fake_api.posts == []


async def test_borrow_book_sends_json_body_through_real_client(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.post("http://api.test/loans").respond(201, json=LOAN)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("borrow_book", BORROW_ARGS)

    assert not result.is_error
    assert json.loads(route.calls.last.request.content) == BORROW_BODY
    assert result.structured_content == LOAN


async def test_return_loan_sends_no_body_through_real_client(
    real_api: ApiClient, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.post(f"http://api.test/loans/{LOAN_ID}/return").respond(200, json=LOAN)

    async with Client(create_server(real_api)) as client:
        result = await client.call_tool("return_loan", {"loan_id": LOAN_ID})

    assert not result.is_error
    assert route.calls.last.request.content == b""
    assert result.structured_content == LOAN
