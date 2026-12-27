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
        """List all loans that are overdue, longest overdue first, with the book, the copy and the
        member.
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
        """Get one loan by its id, which comes from a list of loans or from list_book_copies.

        It gives only bookId and memberId: use get_book and get_member for the details.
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
        """Lend a book to a member. This changes data.

        - Only when asked to lend a specific book to a specific member.
        - Never guess an id: use list_books and find_members. If more than one fits, ask the
          user.
        - The library picks a free copy. Tell the user its inventoryNumber, so they know which
          copy to hand over.
        - A refusal names only the first reason found: do not promise that the loan will work
          once that one is solved.
        - After a timeout the loan may already exist: check list_member_loans before trying
          again.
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
        """Mark a loan as returned. This changes data and cannot be undone with these tools.

        - Only when asked to return a specific loan.
        - Never guess an id: use list_member_loans, list_overdue_loans or list_book_copies. Check
          total: another match may be on a later page.
        - If more than one loan fits, do not choose: ask the user, with the members' card numbers
          from get_member.
        - After a timeout the loan may already be returned: check get_loan before trying again.
        """
        try:
            loan = await api.post(f"/loans/{loan_id}/return")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loan
