"""Tools for the book catalogue."""

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api_client import ApiClient, ApiError
from ..common import READ_ONLY, BookId, Limit, Page

Search = Annotated[
    str,
    Field(
        min_length=1,
        max_length=100,
        description=(
            "One or two distinctive words from the title or the author, in their base form: "
            '"Lalka", not "Lalkę". Every word must be part of the title or the '
            "author, in any order; case and accents are ignored. The ISBN is not searched."
        ),
    ),
]
BookSort = Literal["title", "author", "publishedYear"]
SortOrder = Literal["asc", "desc"]


def register_book_tools(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(title="List books", annotations=READ_ONLY)
    async def list_books(
        search: Search | None = None,
        sort: BookSort = "title",
        order: SortOrder = "asc",
        page: Page = 1,
        limit: Limit = 20,
    ) -> dict[str, Any]:
        """List the books in the catalogue, or search them by title or author.

        - availableCopies: copies that are free now.
        - overdueCopies: copies past their due date; there is no date for when they come back.
        - nextDueAt: the earliest due date among the other copies on loan, or null.
        - When no copy is free, say how many are overdue, if any, and give nextDueAt, if there
          is one.
        - A free copy can still be refused: the member may have an overdue loan, be at the loan
          limit or already have this book.
        """
        try:
            books = await api.get(
                "/books",
                {"search": search, "sort": sort, "order": order, "page": page, "limit": limit},
            )
        except ApiError as e:
            raise ToolError(str(e)) from e
        return books

    @mcp.tool(title="Get book", annotations=READ_ONLY)
    async def get_book(book_id: BookId) -> dict[str, Any]:
        """Get one book by its id, with the same fields as in list_books.

        Use it when you have a book id from a loan.
        """
        try:
            book = await api.get(f"/books/{book_id}")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return book

    @mcp.tool(title="List book copies", annotations=READ_ONLY)
    async def list_book_copies(
        book_id: BookId, page: Page = 1, limit: Limit = 20
    ) -> dict[str, Any]:
        """List the copies of one book, with the active loan of each.

        For "is it available?" or "when will it be back?" list_books is enough.

        - loan is null when the copy is free.
        - Only when the user asks who has a copy: get_loan with the loan's id, then get_member.
        """
        try:
            copies = await api.get(f"/books/{book_id}/copies", {"page": page, "limit": limit})
        except ApiError as e:
            raise ToolError(str(e)) from e
        return copies
