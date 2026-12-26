"""Tools for library members and their loans."""

from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api_client import ApiClient, ApiError
from ..common import READ_ONLY, Limit, LoanStatus, MemberId, Page, member_view

Search = Annotated[
    str,
    Field(
        min_length=1,
        max_length=100,
        description="Words from the member's name, in any order; case and accents are ignored.",
    ),
]


def register_member_tools(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(title="Find members", annotations=READ_ONLY)
    async def find_members(search: Search, page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """Find members by name, to get the member id that other tools need.

        Every word of search must be in the name. Use the base form of a name: for
        "Piotrowi Zielińskiemu" search for "Piotr Zieliński". Each member has an id, a name and a
        cardNumber, the number on their library card. If more than one member has the name the
        user gave, do not choose: ask which card number is meant. Look at total, not only at
        this page. The response is paginated: it has items, total, page and limit; request
        the next page while page * limit < total.
        """
        try:
            found = await api.get("/members", {"search": search, "page": page, "limit": limit})
        except ApiError as e:
            raise ToolError(str(e)) from e
        return {
            "items": [member_view(item) for item in found["items"]],
            "total": found["total"],
            "page": found["page"],
            "limit": found["limit"],
        }

    @mcp.tool(title="Get member", annotations=READ_ONLY)
    async def get_member(member_id: MemberId) -> dict[str, Any]:
        """Get one library member by their id.

        Returns the member's id, name and cardNumber. Fails with a not-found error if no
        member has this id. Member ids come from find_members, list_overdue_loans and
        get_loan.
        """
        try:
            member = await api.get(f"/members/{member_id}")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return member_view(member)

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
