"""Parameter types and annotations shared by the tool modules."""

from typing import Annotated, Any, Literal
from uuid import UUID

from mcp.types import ToolAnnotations
from pydantic import Field

Page = Annotated[int, Field(ge=1, le=1_000_000, description="Page number, starting at 1.")]
Limit = Annotated[int, Field(ge=1, le=100, description="Items per page, at most 100.")]
BookId = Annotated[UUID, Field(description="The book's id (a UUID).")]
MemberId = Annotated[UUID, Field(description="The member's id (a UUID).")]
LoanId = Annotated[UUID, Field(description="The loan's id (a UUID).")]
LoanStatus = Literal["current", "overdue", "returned"]

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

# The only member fields that reach the model; the email address is never among them.
MEMBER_FIELDS = ("id", "name", "cardNumber")


def member_view(member: dict[str, Any]) -> dict[str, Any]:
    """Return only those of MEMBER_FIELDS that are present in the API's member."""
    return {key: member[key] for key in MEMBER_FIELDS if key in member}
