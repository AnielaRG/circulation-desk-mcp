"""Tools for loans across all members."""

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ..api_client import ApiClient, ApiError
from ..common import READ_ONLY, Limit, LoanId, Page


def register_loan_tools(mcp: MCPServer, api: ApiClient) -> None:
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
