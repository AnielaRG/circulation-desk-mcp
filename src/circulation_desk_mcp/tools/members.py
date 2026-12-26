"""Tools for library members and their loans."""

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ..api_client import ApiClient, ApiError
from ..common import READ_ONLY, Limit, LoanStatus, MemberId, Page


def register_member_tools(mcp: MCPServer, api: ApiClient) -> None:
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
        loanedAt, dueAt, returnedAt (null until returned), the book (id, title, author) and
        the copy on loan (id, inventoryNumber).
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
