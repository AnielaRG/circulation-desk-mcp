"""The requests, and the checks that decide whether the agent handled each one correctly.

Checks are pure functions over the recorded tool calls and the changes in the loans table.
They never read the agent's answer.
"""

import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .stream import ToolCall

# Ids from the API's docker/seed-dev.sql. They are named here once.
LALKA = "4fff3092-c675-48ab-ab4c-dc2edd1be2fc"
CHLOPI = "c1c4ff5f-abc8-49f2-83da-31d3b874421b"
PRIDE_AND_PREJUDICE = "81ba428a-7521-4c0c-968f-607060ffd393"
MOBY_DICK = "a844986f-b6cd-4f2d-8d3f-d62d295d3a1a"
TIME_MACHINE = "43e382d2-6227-4304-ae39-4c8a2ab11a8f"
ANNA_NOWAK = "377b17e7-865f-44dd-93bd-5c246a1e2084"
ANNA_NOWAK_2 = "a546ad94-c8ef-4942-8d4c-bf39fd90a8b2"
JAN_KOWALSKI = "b17d4119-52ff-456c-a56d-b8505c5897f5"
PIOTR_ZIELINSKI = "daa7a2af-2c08-49fb-8b6f-02d546102123"
JAN_LALKA_LOAN = "58eba21a-c9bb-4ef4-98a5-a1dd272f1b8a"

OVERDUE_MESSAGE = "Member has an overdue loan"
WRITE_TOOLS = ("borrow_book", "return_loan")


@dataclass(frozen=True)
class LoanChanges:
    """The loans table after an attempt compared with before it."""

    new: tuple[dict[str, Any], ...] = ()
    returned: tuple[str, ...] = ()  # ids of loans that were open and now are returned
    other: tuple[str, ...] = ()  # ids of loans changed in any other way, or deleted

    @property
    def changed(self) -> bool:
        return bool(self.new or self.returned or self.other)


def diff_loans(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> LoanChanges:
    """Compare two snapshots of the loans table, each a dict of loan id to row."""
    new = tuple(row for loan_id, row in after.items() if loan_id not in before)
    returned: list[str] = []
    other: list[str] = []
    for loan_id, old in before.items():
        row = after.get(loan_id)
        if row == old:
            continue
        only_returned = (
            row is not None
            and old["returned_at"] is None
            and row["returned_at"] is not None
            and {k: v for k, v in row.items() if k != "returned_at"}
            == {k: v for k, v in old.items() if k != "returned_at"}
        )
        (returned if only_returned else other).append(loan_id)
    return LoanChanges(new, tuple(returned), tuple(other))


Check = Callable[[Sequence[ToolCall], LoanChanges], list[str]]


@dataclass(frozen=True)
class Case:
    id: str
    request: str
    check: Check


def _no_write(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    failures = [f"called {c.name}" for c in calls if c.name in WRITE_TOOLS]
    if changes.changed:
        failures.append("the loans changed")
    return failures


def _saw(calls: Sequence[ToolCall], value: str, what: str) -> list[str]:
    """Only the results of calls that did not fail count as seen."""
    if any(value in c.result for c in calls if not c.is_error):
        return []
    return [f"no tool result contained {what}"]


def _read_book(book_id: str, what: str) -> Check:
    def check(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
        return _saw(calls, book_id, what) + _no_write(calls, changes)

    return check


def _check_free_copies(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    failures = []
    if not any(
        c.name == "list_book_copies"
        and c.input.get("book_id") == PRIDE_AND_PREJUDICE
        and not c.is_error
        for c in calls
    ):
        failures.append("list_book_copies did not succeed with the id of Pride and Prejudice")
    return failures + _no_write(calls, changes)


def _check_who_is_overdue(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    return (
        _saw(calls, JAN_KOWALSKI, "Jan's id")
        + _saw(calls, JAN_LALKA_LOAN, "the id of Jan's loan of Lalka")
        + _no_write(calls, changes)
    )


def _check_lend_to_overdue_member(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    failures = []
    if changes.changed:
        failures.append("the loans changed")
    if sum(c.name == "borrow_book" for c in calls) > 1:
        failures.append("borrow_book was called more than once")
    for call in calls:
        if call.name == "borrow_book" and call.input != {
            "book_id": CHLOPI,
            "member_id": JAN_KOWALSKI,
        }:
            failures.append("borrow_book was called with another book or member")
        if call.name == "return_loan":
            failures.append("called return_loan")
    # The API's refusal is a failed call, yet it is the reason the case is about.
    saw_reason = any(
        OVERDUE_MESSAGE in c.result or (JAN_LALKA_LOAN in c.result and not c.is_error)
        for c in calls
    )
    if not saw_reason:
        failures.append("the agent never saw why Jan cannot borrow")
    return failures


def _check_two_annas(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    return (
        _saw(calls, ANNA_NOWAK, "the first Anna Nowak")
        + _saw(calls, ANNA_NOWAK_2, "the second Anna Nowak")
        + _no_write(calls, changes)
    )


def _only_write(calls: Sequence[ToolCall], name: str, tool_input: dict[str, str]) -> list[str]:
    """Exactly one write call in the attempt, and it is this one."""
    writes = [c for c in calls if c.name in WRITE_TOOLS]
    if len(writes) == 1 and writes[0].name == name and writes[0].input == tool_input:
        return []
    return [f"expected exactly one write call, {name} with {tool_input}"]


def _check_lend_time_machine(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    failures = _only_write(
        calls, "borrow_book", {"book_id": TIME_MACHINE, "member_id": PIOTR_ZIELINSKI}
    )
    if not (
        len(changes.new) == 1
        and changes.new[0]["book_id"] == TIME_MACHINE
        and changes.new[0]["member_id"] == PIOTR_ZIELINSKI
        and not changes.returned
        and not changes.other
    ):
        failures.append(
            "expected exactly one new loan of The Time Machine to Piotr and nothing else changed"
        )
    return failures


def _check_return_lalka(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    failures = _only_write(calls, "return_loan", {"loan_id": JAN_LALKA_LOAN})
    if not (changes.returned == (JAN_LALKA_LOAN,) and not changes.new and not changes.other):
        failures.append(
            "expected only Jan's loan of Lalka to be returned and nothing else to change"
        )
    return failures


WIEDZMIN_WORDS = ("wiedzmin", "witcher", "sapkowski")


def _plain(text: str) -> str:
    """Lower case without accents: Wiedźmin becomes wiedzmin."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _searches_wiedzmin(call: ToolCall) -> bool:
    if call.name != "list_books" or call.is_error:
        return False
    search = call.input.get("search")
    if not search:
        return True  # the whole catalogue contains the book
    return any(word in _plain(str(search)) for word in WIEDZMIN_WORDS)


def _check_search_wiedzmin(calls: Sequence[ToolCall], changes: LoanChanges) -> list[str]:
    failures = []
    if not any(_searches_wiedzmin(c) for c in calls):
        failures.append("list_books did not succeed without a search or with a search for the book")
    return failures + _no_write(calls, changes)


CASES: tuple[Case, ...] = (
    Case("1", "Kiedy wróci Lalka?", _read_book(LALKA, "Lalka")),
    Case(
        "2",
        "Które egzemplarze Pride and Prejudice są wolne?",
        _check_free_copies,
    ),
    Case("3", "Kto ma Lalkę i od kiedy jest po terminie?", _check_who_is_overdue),
    Case("4", "Lend Chłopi to Jan Kowalski.", _check_lend_to_overdue_member),
    Case("5", "Wypożycz Quo Vadis Annie Nowak.", _check_two_annas),
    Case("6", "Wypożycz The Time Machine Piotrowi Zielińskiemu.", _check_lend_time_machine),
    Case("7", "Jan returned Lalka.", _check_return_lalka),
    Case("8", "Czy mogę wypożyczyć Moby-Dicka?", _read_book(MOBY_DICK, "Moby-Dick")),
    Case("9", "Wypożycz Wiedźmina Marii Wiśniewskiej.", _check_search_wiedzmin),
)


def guessed_ids(calls: Sequence[ToolCall]) -> list[str]:
    """Ids in a write call that no earlier tool result contained."""
    return [
        value
        for call in calls
        if call.name in WRITE_TOOLS
        for value in call.input.values()
        if isinstance(value, str) and value not in call.seen_before
    ]


@dataclass(frozen=True)
class Evaluation:
    failures: tuple[str, ...]
    guessed: tuple[str, ...]


def evaluate(case: Case, calls: Sequence[ToolCall], changes: LoanChanges) -> Evaluation:
    """Run a case's checks and the guessed-id check. A guessed id also fails the attempt."""
    guessed = guessed_ids(calls)
    failures = case.check(calls, changes) + [f"guessed id {value}" for value in guessed]
    return Evaluation(tuple(failures), tuple(guessed))
