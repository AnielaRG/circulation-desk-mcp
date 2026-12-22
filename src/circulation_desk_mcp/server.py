"""MCP server exposing the Circulation Desk API as tools."""

from mcp.server import MCPServer

from .api_client import ApiClient
from .tools.books import register_book_tools
from .tools.loans import register_loan_tools
from .tools.members import register_member_tools


def create_server(api: ApiClient) -> MCPServer:
    mcp = MCPServer("circulation-desk")
    register_book_tools(mcp, api)
    register_member_tools(mcp, api)
    register_loan_tools(mcp, api)
    return mcp
