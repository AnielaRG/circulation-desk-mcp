"""Parameter types and annotations shared by the tool modules."""

from typing import Annotated, Literal
from uuid import UUID

from mcp.types import ToolAnnotations
from pydantic import Field

Page = Annotated[int, Field(ge=1, description="Page number, starting at 1.")]
Limit = Annotated[int, Field(ge=1, le=100, description="Items per page, at most 100.")]
BookId = Annotated[UUID, Field(description="The book's id (a UUID).")]
MemberId = Annotated[UUID, Field(description="The member's id (a UUID).")]
LoanId = Annotated[UUID, Field(description="The loan's id (a UUID).")]
LoanStatus = Literal["current", "overdue", "returned"]

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
