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
        description=(
            "Words from the member's name, in their base form: "
            '"Piotr Zieliński", not "Piotrowi Zielińskiemu". Every word must be part '
            "of the name, in any order; case and accents are ignored."
        ),
    ),
]


def register_member_tools(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(title="Find members", annotations=READ_ONLY)
    async def find_members(search: Search, page: Page = 1, limit: Limit = 20) -> dict[str, Any]:
        """Find members by name, to get the member id that other tools need.

        If more than one member has the name, do not choose: ask which cardNumber is meant. Look
        at total, not only at this page.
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
        """Get a member's name and library card number by their id."""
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
        """List one member's loans, newest first.

        status is current (not yet due), overdue or returned; omit it for all loans.
        """
        try:
            loans = await api.get(
                f"/members/{member_id}/loans",
                {"status": status, "page": page, "limit": limit},
            )
        except ApiError as e:
            raise ToolError(str(e)) from e
        return loans
