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
            "Words from the title or the author, in any order; every word must match, "
            "so one or two distinctive words work best. Case and accents are ignored. "
            "The ISBN is not searched."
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
        """List or search the books in the catalogue.

        To find a book by its title or author, use search instead of paging through the whole
        catalogue. Use the base form of a word: for "Lalkę" search for "Lalka". When the user
        wants to borrow a book and more than one fits, ask which one is meant. Each book has
        its id, isbn, title, author, publishedYear (may be null; those books come last when
        sorting by year), totalCopies and availableCopies. availableCopies is how many copies
        are free now; 0 means that every copy is on loan, unless totalCopies is 0 too. Even
        when a copy is free, borrowing is refused if the member has reached the loan limit or
        already has a copy of the same book; list_member_loans shows what a member has.
        The response is paginated: it has items, total, page and limit; request the next page
        while page * limit < total.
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
        """Get one book by its id.

        Returns the book's id, isbn, title, author, publishedYear (may be null), createdAt,
        totalCopies and availableCopies. availableCopies is how many copies are free now; 0
        means that every copy is on loan, unless totalCopies is 0 too. Even when a copy is
        free, borrowing is refused if the member has reached the loan limit or already has a
        copy of the same book; list_member_loans shows what a member has. Fails with a
        not-found error if no book has this id. Use it when you have a book id from a loan;
        list_books already returns the same fields.
        """
        try:
            book = await api.get(f"/books/{book_id}")
        except ApiError as e:
            raise ToolError(str(e)) from e
        return book
