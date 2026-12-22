"""MCP server exposing the Circulation Desk API as tools."""

from typing import Annotated, Any, Literal
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .api_client import ApiClient, ApiError

Page = Annotated[int, Field(ge=1, description="Page number, starting at 1.")]
Limit = Annotated[int, Field(ge=1, le=100, description="Items per page, at most 100.")]
BookId = Annotated[UUID, Field(description="The book's id (a UUID).")]
MemberId = Annotated[UUID, Field(description="The member's id (a UUID).")]
LoanId = Annotated[UUID, Field(description="The loan's id (a UUID).")]
LoanStatus = Literal["current", "overdue", "returned"]

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def create_server(api: ApiClient) -> MCPServer:
    mcp = MCPServer("circulation-desk")

    @mcp.tool(
        title="List overdue loans",
        annotations=READ_ONLY,
    )
    async def list_overdue_loans(page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """List loans that are past their due date and not yet returned, longest overdue first.

        Use this to find which members should return which books.
        Each loan has its id, the book (id, title, author), the member (id, name), loanedAt and
        dueAt as ISO 8601 timestamps. The response is paginated: it has items, total, page
        and limit; request the next page while page * limit < total.
        """
        try:
            loans = await api.get("/loans/overdue", {"page": page, "limit": limit})
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loans

    @mcp.tool(title="List books", annotations=READ_ONLY)
    async def list_books(page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """List the books in the catalogue, sorted by title.

        Use this to find a book's id from its title or author by paging through the results.
        Each book has its id, isbn, title, author and publishedYear (may be null). It does
        not say whether a book is on loan. The response is paginated: it has items, total,
        page and limit; request the next page while page * limit < total.
        """
        try:
            books = await api.get("/books", {"page": page, "limit": limit})
        except ApiError as e:
            raise ToolError(str(e)) from e
        return books

    @mcp.tool(title="Get book", annotations=READ_ONLY)
    async def get_book(book_id: BookId) -> dict[str, Any]:
        """Get one book by its id.

        Returns the book's id, isbn, title, author, publishedYear (may be null) and
        createdAt. Fails with a not-found error if no book has this id. Use it when you
        have a book id from a loan; list_books already returns the same fields.
        """
        try:
            book = await api.get(f"/books/{book_id}")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return book

    @mcp.tool(title="Get member", annotations=READ_ONLY)
    async def get_member(member_id: MemberId) -> dict[str, Any]:
        """Get one library member by their id.

        Returns the member's id and name. Fails with a not-found error if no member has
        this id. Member ids come from list_overdue_loans and get_loan.
        """
        try:
            member = await api.get(f"/members/{member_id}")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return {key: member[key] for key in ("id", "name")}

    @mcp.tool(title="List member loans", annotations=READ_ONLY)
    async def list_member_loans(
        member_id: MemberId,
        status: LoanStatus | None = None,
        page: Page = 1,
        limit: Limit = 20,
    ) -> dict[str, Any]:
        """List a member's loans, newest first, optionally filtered by status.

        Use this to see what one member has borrowed; for overdue loans across all members,
        use list_overdue_loans. status is current (on loan, not yet due), overdue (on loan,
        past due) or returned; omit it for all loans. Each loan has its id, status,
        loanedAt, dueAt, returnedAt (null until returned) and the book (id, title, author).
        The response is paginated: it has items, total, page and limit; request the next
        page while page * limit < total. Fails with a not-found error if the member does
        not exist.
        """
        try:
            loans = await api.get(
                f"/members/{member_id}/loans",
                {"status": status, "page": page, "limit": limit},
            )
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loans

    @mcp.tool(title="Get loan", annotations=READ_ONLY)
    async def get_loan(loan_id: LoanId) -> dict[str, Any]:
        """Get one loan by its id.

        Returns the loan's id, bookId, memberId, loanedAt, dueAt and returnedAt (null until
        returned). It has no status and no book or member details: use get_book and
        get_member for those. Fails with a not-found error if no loan has this id.
        Loan ids come from list_overdue_loans and list_member_loans.
        """
        try:
            loan = await api.get(f"/loans/{loan_id}")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loan

    return mcp
