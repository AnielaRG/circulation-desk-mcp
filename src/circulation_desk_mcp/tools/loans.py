"""Tools for loans across all members."""

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from ..api_client import ApiClient, ApiError
from ..common import READ_ONLY, BookId, Limit, LoanId, MemberId, Page, member_view


def register_loan_tools(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(
        title="List overdue loans",
        annotations=READ_ONLY,
    )
    async def list_overdue_loans(page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """List loans that are past their due date and not yet returned, longest overdue first.

        Use this to find which members should return which books.
        Each loan has its id, the book (id, title, author), the copy on loan (id,
        inventoryNumber), the member (id, name), loanedAt and dueAt as ISO 8601 timestamps.
        The response is paginated: it has items, total, page and limit; request the next
        page while page * limit < total.
        """
        try:
            loans = await api.get("/loans/overdue", {"page": page, "limit": limit})
        except ApiError as e:
            raise ToolError(str(e)) from e
        return {
            **loans,
            "items": [{**loan, "member": member_view(loan["member"])} for loan in loans["items"]],
        }

    @mcp.tool(title="Get loan", annotations=READ_ONLY)
    async def get_loan(loan_id: LoanId) -> dict[str, Any]:
        """Get one loan by its id.

        Returns the loan's id, bookId, memberId, the copy on loan (id, inventoryNumber),
        loanedAt, dueAt and returnedAt (null until returned). It has no status and no book
        or member details: use get_book and get_member for those. Fails with a not-found
        error if no loan has this id. Loan ids come from list_overdue_loans,
        list_member_loans and list_book_copies.
        """
        try:
            loan = await api.get(f"/loans/{loan_id}")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loan

    @mcp.tool(
        title="Borrow book",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def borrow_book(book_id: BookId, member_id: MemberId) -> dict[str, Any]:
        """Lend a copy of a book to a member by creating a new loan. This changes data.

        A book can have several copies; the library picks a free one. Tell the user its
        inventoryNumber, so they know which copy to hand over.
        Use it only when asked to lend a specific book to a specific member. Find the book
        id with list_books and its search; member ids from find_members, list_overdue_loans
        and get_loan. If you only have a name, use find_members; never guess an id. Returns
        the new loan: its id, bookId, memberId, copy (id, inventoryNumber), loanedAt, dueAt
        and returnedAt (null). Fails if the book or member does not exist, if no copy of the
        book is free, if the member already has a copy of this book, if the member has an
        overdue loan, or if the member has reached the limit of active loans; the error
        message names only the first reason found, so do not promise that the loan will
        work once that one is solved. If the call times out, the loan may already exist:
        check list_member_loans before trying again.
        """
        try:
            loan = await api.post("/loans", {"bookId": str(book_id), "memberId": str(member_id)})
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loan

    @mcp.tool(
        title="Return loan",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def return_loan(loan_id: LoanId) -> dict[str, Any]:
        """Mark a loan as returned by setting its returnedAt. This changes data.

        It cannot be undone with these tools. Use it only when asked to return a specific
        loan. If more than one loan fits, for example because two members have the same
        name, do not choose: ask the user, with the card numbers from get_member. Loan ids
        come from list_member_loans, list_overdue_loans and list_book_copies. Returns the
        updated loan: its id, bookId, memberId, copy (id, inventoryNumber), loanedAt, dueAt
        and returnedAt. Fails if the loan does not exist or was already returned. If the
        call times out, the loan may already be returned: check get_loan before trying
        again.
        """
        try:
            loan = await api.post(f"/loans/{loan_id}/return")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loan
