"""MCP server exposing the Circulation Desk API as tools."""

from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from .api_client import ApiClient, ApiError

Page = Annotated[int, Field(ge=1, description="Page number, starting at 1.")]
Limit = Annotated[int, Field(ge=1, le=100, description="Loans per page, at most 100.")]


def create_server(api: ApiClient) -> MCPServer:
    mcp = MCPServer("circulation-desk")

    @mcp.tool(
        title="List overdue loans",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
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

    return mcp
