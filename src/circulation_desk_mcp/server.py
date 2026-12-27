"""MCP server exposing the Circulation Desk API as tools."""

from mcp.server import MCPServer

from .api_client import ApiClient
from .tools.books import register_book_tools
from .tools.loans import register_loan_tools
from .tools.members import register_member_tools

INSTRUCTIONS = """\
The lending desk of a small library: books, their copies, members and loans.

- Take every id from a tool result; never guess one.
- Lists are paginated: request the next page while page * limit < total.
- dueAt and nextDueAt say when a copy is due, not that it will be back that day.
- The library decides what is overdue: where a result has status or overdueCopies, use it
  instead of comparing dates.
"""


def create_server(api: ApiClient) -> MCPServer:
    mcp = MCPServer("circulation-desk", instructions=INSTRUCTIONS)
    register_book_tools(mcp, api)
    register_member_tools(mcp, api)
    register_loan_tools(mcp, api)
    return mcp
