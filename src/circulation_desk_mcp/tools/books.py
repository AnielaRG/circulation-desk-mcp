"""Tools for the book catalogue."""

from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from ..api_client import ApiClient, ApiError
from ..common import READ_ONLY, BookId, Limit, Page


def register_book_tools(mcp: MCPServer, api: ApiClient) -> None:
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
