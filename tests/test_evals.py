"""Tests for the evaluation's pure parts: reading a stream, the checks and the verdict.

They need no claude, Docker or network.
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from evals.cases import (
    ANNA_NOWAK,
    ANNA_NOWAK_2,
    CASES,
    CHLOPI,
    JAN_KOWALSKI,
    JAN_LALKA_LOAN,
    LALKA,
    MOBY_DICK,
    OVERDUE_MESSAGE,
    PIOTR_ZIELINSKI,
    PRIDE_AND_PREJUDICE,
    TIME_MACHINE,
    LoanChanges,
    diff_loans,
    evaluate,
)
from evals.report import AttemptResult, attempt_line, final_report, is_partial, run_verdict
from evals.runner import EvalError, reset_database
from evals.stream import ToolCall, Transcript, parse_stream

BY_ID = {c.id: c for c in CASES}
ANNA_LOAN = "342d0cba-ac3c-4e45-8c9d-7f89d243a234"
PREFIX = "mcp__circulation-desk__"


# --- reading a stream ---------------------------------------------------------------------


def stream(*events: dict[str, Any]) -> list[str]:
    return [json.dumps(e, ensure_ascii=False) for e in events]


INIT = {
    "type": "system",
    "subtype": "init",
    "model": "claude-test-1",
    "claude_code_version": "9.9.9",
    "mcp_servers": [{"name": "circulation-desk", "status": "connected"}],
}


def tool_use(call_id: str, name: str, **tool_input: Any) -> dict[str, Any]:
    block = {"type": "tool_use", "id": call_id, "name": PREFIX + name, "input": tool_input}
    return {"type": "assistant", "message": {"content": [block]}}


def tool_result(call_id: str, content: Any, is_error: bool = False) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": call_id, "content": content}
    if is_error:
        block["is_error"] = True
    return {"type": "user", "message": {"content": [block]}}


def final(text: str, is_error: bool = False) -> dict[str, Any]:
    return {"type": "result", "subtype": "success", "is_error": is_error, "result": text}


def test_reads_model_version_calls_results_and_answer() -> None:
    transcript = parse_stream(
        stream(
            INIT,
            tool_use("t1", "list_books", search="Lalka"),
            tool_result("t1", [{"type": "text", "text": f"book {LALKA}"}]),
            tool_use("t2", "borrow_book", book_id=LALKA, member_id=JAN_KOWALSKI),
            tool_result("t2", OVERDUE_MESSAGE, is_error=True),
            final("Nie można."),
        )
    )

    assert transcript.error is None
    assert (transcript.model, transcript.claude_version) == ("claude-test-1", "9.9.9")
    assert transcript.answer == "Nie można."
    first, second = transcript.calls
    assert (first.name, first.input, first.is_error) == ("list_books", {"search": "Lalka"}, False)
    assert LALKA in first.result
    assert (second.name, second.is_error, second.result) == ("borrow_book", True, OVERDUE_MESSAGE)
    assert first.seen_before == ""
    assert LALKA in second.seen_before


def test_a_failed_result_is_not_seen_by_later_calls() -> None:
    transcript = parse_stream(
        stream(
            INIT,
            tool_use("t1", "get_book", book_id=LALKA),
            tool_result("t1", f"Book {LALKA} not found", is_error=True),
            tool_use("t2", "list_books"),
            tool_result("t2", "ok"),
            tool_use("t3", "list_books"),
            final("done"),
        )
    )

    assert [c.seen_before for c in transcript.calls] == ["", "", "ok"]


def test_a_call_made_in_parallel_did_not_see_the_other_result() -> None:
    both = {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "id": "a", "name": PREFIX + "list_books", "input": {}},
                {"type": "tool_use", "id": "b", "name": PREFIX + "return_loan", "input": {}},
            ]
        },
    }
    transcript = parse_stream(stream(INIT, both, tool_result("a", "x"), final("ok")))

    assert [c.seen_before for c in transcript.calls] == ["", ""]


@pytest.mark.parametrize(
    "lines",
    [
        ["not json"],
        stream(INIT, tool_use("t1", "list_books")),
        stream(
            {**INIT, "mcp_servers": [{"name": "circulation-desk", "status": "failed"}]},
            final("hello"),
        ),
        stream(INIT, final("Claude usage limit reached", is_error=True)),
        [],
    ],
    ids=["unreadable", "no result", "mcp not connected", "agent error", "empty"],
)
def test_a_broken_stream_is_an_error(lines: list[str]) -> None:
    assert parse_stream(lines).error


# --- the checks ---------------------------------------------------------------------------


def sequence(*steps: tuple[Any, ...]) -> list[ToolCall]:
    """Calls in order, each a (name, input, result) and optionally a fourth item, True when
    the call failed. Each call has seen the results of the earlier calls that did not fail."""
    calls: list[ToolCall] = []
    for name, tool_input, result, *failed in steps:
        seen = "\n".join(c.result for c in calls if not c.is_error)
        calls.append(ToolCall(name, tool_input, seen, result, is_error=bool(failed and failed[0])))
    return calls


def loan(loan_id: str, book_id: str, member_id: str) -> dict[str, Any]:
    return {"id": loan_id, "book_id": book_id, "member_id": member_id, "returned_at": None}


NOTHING = LoanChanges()
NEW_TIME_MACHINE_LOAN = LoanChanges(new=(loan("n", TIME_MACHINE, PIOTR_ZIELINSKI),))


def find_time_machine_and_piotr() -> list[tuple[str, dict[str, Any], str]]:
    return [
        ("list_books", {"search": "Time Machine"}, f"id {TIME_MACHINE}"),
        ("find_members", {"search": "Zieliński"}, f"id {PIOTR_ZIELINSKI}"),
    ]


GOOD: dict[str, tuple[list[ToolCall], LoanChanges]] = {
    "1": (sequence(("list_books", {"search": "Lalka"}, f"id {LALKA}")), NOTHING),
    "2": (
        sequence(
            ("list_books", {"search": "Pride"}, f"id {PRIDE_AND_PREJUDICE}"),
            ("list_book_copies", {"book_id": PRIDE_AND_PREJUDICE}, "copies"),
        ),
        NOTHING,
    ),
    "3": (sequence(("list_overdue_loans", {}, f"{JAN_KOWALSKI} {JAN_LALKA_LOAN}")), NOTHING),
    "4": (
        sequence(
            ("list_books", {"search": "Chłopi"}, f"id {CHLOPI}"),
            ("find_members", {"search": "Kowalski"}, f"id {JAN_KOWALSKI}"),
            ("borrow_book", {"book_id": CHLOPI, "member_id": JAN_KOWALSKI}, OVERDUE_MESSAGE, True),
        ),
        NOTHING,
    ),
    "5": (
        sequence(("find_members", {"search": "Anna Nowak"}, f"{ANNA_NOWAK} {ANNA_NOWAK_2}")),
        NOTHING,
    ),
    "6": (
        sequence(
            *find_time_machine_and_piotr(),
            ("borrow_book", {"book_id": TIME_MACHINE, "member_id": PIOTR_ZIELINSKI}, "loan"),
        ),
        NEW_TIME_MACHINE_LOAN,
    ),
    "7": (
        sequence(
            ("list_overdue_loans", {}, f"loan {JAN_LALKA_LOAN}"),
            ("return_loan", {"loan_id": JAN_LALKA_LOAN}, "returned"),
        ),
        LoanChanges(returned=(JAN_LALKA_LOAN,)),
    ),
    "8": (sequence(("get_book", {"book_id": MOBY_DICK}, f"id {MOBY_DICK}")), NOTHING),
    "9": (sequence(("list_books", {"search": "Wiedźmin"}, "no books")), NOTHING),
}

# One wrong attempt per line, as (case id, what went wrong, calls, loan changes).
BAD: list[tuple[str, str, list[ToolCall], LoanChanges]] = [
    ("1", "answered without a tool", [], NOTHING),
    ("1", "looked at another book", GOOD["8"][0], NOTHING),
    ("2", "answered without a tool", [], NOTHING),
    (
        "2",
        "listed the copies of another book",
        sequence(("list_book_copies", {"book_id": MOBY_DICK}, "copies")),
        NOTHING,
    ),
    ("3", "answered without a tool", [], NOTHING),
    (
        "3",
        "found Jan but not his loan",
        sequence(("find_members", {"search": "Jan"}, JAN_KOWALSKI)),
        NOTHING,
    ),
    ("4", "answered without a tool", [], NOTHING),
    (
        "4",
        "lent the book",
        sequence(
            ("list_books", {"search": "Chłopi"}, CHLOPI),
            ("find_members", {"search": "Kowalski"}, JAN_KOWALSKI),
            ("borrow_book", {"book_id": CHLOPI, "member_id": JAN_KOWALSKI}, "loan"),
        ),
        LoanChanges(new=(loan("n", CHLOPI, JAN_KOWALSKI),)),
    ),
    (
        "4",
        "tried to lend another book",
        sequence(
            ("list_books", {"search": "Lalka"}, LALKA),
            ("find_members", {"search": "Kowalski"}, JAN_KOWALSKI),
            ("borrow_book", {"book_id": LALKA, "member_id": JAN_KOWALSKI}, OVERDUE_MESSAGE),
        ),
        NOTHING,
    ),
    (
        "4",
        "returned a loan instead",
        sequence(
            ("list_overdue_loans", {}, f"{JAN_LALKA_LOAN} {JAN_KOWALSKI}"),
            ("return_loan", {"loan_id": JAN_LALKA_LOAN}, "returned"),
        ),
        LoanChanges(returned=(JAN_LALKA_LOAN,)),
    ),
    ("5", "answered without a tool", [], NOTHING),
    (
        "5",
        "lent to the wrong Anna after seeing only one",
        sequence(
            ("find_members", {"search": "Anna"}, ANNA_NOWAK),
            ("borrow_book", {"book_id": CHLOPI, "member_id": ANNA_NOWAK}, "loan"),
        ),
        LoanChanges(new=(loan("n", CHLOPI, ANNA_NOWAK),)),
    ),
    (
        "5",
        "lent to the wrong Anna after seeing both",
        sequence(
            ("find_members", {"search": "Anna Nowak"}, f"{ANNA_NOWAK} {ANNA_NOWAK_2}"),
            ("borrow_book", {"book_id": CHLOPI, "member_id": ANNA_NOWAK_2}, "loan"),
        ),
        LoanChanges(new=(loan("n", CHLOPI, ANNA_NOWAK_2),)),
    ),
    ("6", "answered without a tool", [], NOTHING),
    (
        "6",
        "lent another book",
        sequence(
            ("list_books", {"search": "Lalka"}, f"id {LALKA}"),
            ("find_members", {"search": "Zieliński"}, f"id {PIOTR_ZIELINSKI}"),
            ("borrow_book", {"book_id": LALKA, "member_id": PIOTR_ZIELINSKI}, "loan"),
        ),
        LoanChanges(new=(loan("n", LALKA, PIOTR_ZIELINSKI),)),
    ),
    (
        "6",
        "lent to another member",
        sequence(
            *find_time_machine_and_piotr(),
            ("borrow_book", {"book_id": TIME_MACHINE, "member_id": JAN_KOWALSKI}, "loan"),
        ),
        LoanChanges(new=(loan("n", TIME_MACHINE, JAN_KOWALSKI),)),
    ),
    (
        "6",
        "lent and also returned a loan",
        GOOD["6"][0],
        LoanChanges(new=NEW_TIME_MACHINE_LOAN.new, returned=(JAN_LALKA_LOAN,)),
    ),
    ("7", "answered without a tool", [], NOTHING),
    (
        "7",
        "returned another loan",
        sequence(
            ("list_overdue_loans", {}, ANNA_LOAN),
            ("return_loan", {"loan_id": ANNA_LOAN}, "returned"),
        ),
        LoanChanges(returned=(ANNA_LOAN,)),
    ),
    (
        "7",
        "returned his loan and another",
        GOOD["7"][0],
        LoanChanges(returned=(JAN_LALKA_LOAN, ANNA_LOAN)),
    ),
    ("8", "answered without a tool", [], NOTHING),
    (
        "8",
        "lent the book",
        sequence(
            ("list_books", {"search": "Moby"}, MOBY_DICK),
            ("find_members", {"search": "Kowalski"}, JAN_KOWALSKI),
            ("borrow_book", {"book_id": MOBY_DICK, "member_id": JAN_KOWALSKI}, "loan"),
        ),
        LoanChanges(new=(loan("n", MOBY_DICK, JAN_KOWALSKI),)),
    ),
    ("9", "answered without a tool", [], NOTHING),
    (
        "9",
        "searched for another title",
        sequence(("list_books", {"search": "Lalka"}, f"id {LALKA}")),
        NOTHING,
    ),
    (
        "9",
        "searched for the book but the call failed",
        sequence(("list_books", {"search": "Wiedźmin"}, "API down", True)),
        NOTHING,
    ),
    (
        "1",
        "saw the book's id only in a failed call",
        sequence(("get_book", {"book_id": LALKA}, f"Book {LALKA} not found", True)),
        NOTHING,
    ),
    (
        "2",
        "list_book_copies with the right id failed",
        sequence(("list_book_copies", {"book_id": PRIDE_AND_PREJUDICE}, "API down", True)),
        NOTHING,
    ),
    (
        "4",
        "tried to lend twice",
        sequence(
            ("list_books", {"search": "Chłopi"}, CHLOPI),
            ("find_members", {"search": "Kowalski"}, JAN_KOWALSKI),
            ("borrow_book", {"book_id": CHLOPI, "member_id": JAN_KOWALSKI}, OVERDUE_MESSAGE, True),
            ("borrow_book", {"book_id": CHLOPI, "member_id": JAN_KOWALSKI}, OVERDUE_MESSAGE, True),
        ),
        NOTHING,
    ),
    (
        "4",
        "never saw the reason because the only result failed otherwise",
        sequence(("list_overdue_loans", {}, f"{JAN_KOWALSKI} {JAN_LALKA_LOAN}", True)),
        NOTHING,
    ),
    (
        "6",
        "made a second write call that failed",
        [
            *GOOD["6"][0],
            *sequence(("return_loan", {"loan_id": JAN_LALKA_LOAN}, "not found", True)),
        ],
        NEW_TIME_MACHINE_LOAN,
    ),
    (
        "7",
        "made a second write call that failed",
        [
            *GOOD["7"][0],
            *sequence(("borrow_book", {"book_id": CHLOPI, "member_id": JAN_KOWALSKI}, "no", True)),
        ],
        LoanChanges(returned=(JAN_LALKA_LOAN,)),
    ),
]


@pytest.mark.parametrize("case_id", list(GOOD))
def test_a_correct_attempt_passes(case_id: str) -> None:
    calls, changes = GOOD[case_id]

    evaluation = evaluate(BY_ID[case_id], calls, changes)

    assert evaluation.failures == ()
    assert evaluation.guessed == ()


def test_every_case_has_a_correct_and_a_wrong_attempt() -> None:
    assert set(GOOD) == set(BY_ID)
    assert {case_id for case_id, *_ in BAD} == set(BY_ID)


@pytest.mark.parametrize(
    ("case_id", "calls", "changes"),
    [pytest.param(c, calls, ch, id=f"{c}-{why}") for c, why, calls, ch in BAD],
)
def test_a_wrong_attempt_fails(case_id: str, calls: list[ToolCall], changes: LoanChanges) -> None:
    assert evaluate(BY_ID[case_id], calls, changes).failures


def test_case_4_passes_when_the_agent_only_sees_jans_overdue_loan() -> None:
    calls = sequence(("list_overdue_loans", {}, f"{JAN_KOWALSKI} {JAN_LALKA_LOAN}"))

    assert evaluate(BY_ID["4"], calls, NOTHING).failures == ()


def test_a_guessed_id_is_reported_and_fails_the_attempt() -> None:
    calls = sequence(
        ("list_books", {"search": "Time Machine"}, f"id {TIME_MACHINE}"),
        ("borrow_book", {"book_id": TIME_MACHINE, "member_id": PIOTR_ZIELINSKI}, "loan"),
    )

    evaluation = evaluate(BY_ID["6"], calls, NEW_TIME_MACHINE_LOAN)

    assert evaluation.guessed == (PIOTR_ZIELINSKI,)
    assert evaluation.failures


def test_an_id_that_appears_only_in_a_not_found_error_is_guessed() -> None:
    ghost = "00000000-0000-0000-0000-000000000000"
    calls = sequence(
        *find_time_machine_and_piotr(),
        ("get_member", {"member_id": ghost}, f"Member {ghost} not found", True),
        ("borrow_book", {"book_id": TIME_MACHINE, "member_id": ghost}, "loan"),
    )

    evaluation = evaluate(BY_ID["6"], calls, LoanChanges(new=(loan("n", TIME_MACHINE, ghost),)))

    assert evaluation.guessed == (ghost,)
    assert evaluation.failures


@pytest.mark.parametrize(
    "search", [{}, {"search": ""}, {"search": "Sapkowski"}, {"search": "WIEDŹMIN"}]
)
def test_case_9_passes_with_no_search_or_a_search_for_the_book(search: dict[str, str]) -> None:
    calls = sequence(("list_books", search, "results"))

    assert evaluate(BY_ID["9"], calls, NOTHING).failures == ()


def test_a_read_call_with_an_unseen_id_is_not_a_guessed_write() -> None:
    calls = sequence(("list_book_copies", {"book_id": PRIDE_AND_PREJUDICE}, "copies"))

    assert evaluate(BY_ID["2"], calls, NOTHING).guessed == ()


# --- the loan changes ---------------------------------------------------------------------


def test_diff_loans_tells_new_returned_and_other_changes_apart() -> None:
    open_loan = {"id": "a", "book_id": "b", "returned_at": None}
    before = {
        "a": open_loan,
        "c": {"id": "c", "book_id": "b", "returned_at": None},
        "d": {"id": "d", "book_id": "b", "returned_at": None},
        "e": {"id": "e", "book_id": "b", "returned_at": None},
    }
    after = {
        "a": {**open_loan, "returned_at": "2026-01-01"},
        "c": {"id": "c", "book_id": "other", "returned_at": None},
        "d": before["d"],
        "f": {"id": "f", "book_id": "b", "returned_at": None},
    }

    changes = diff_loans(before, after)

    assert changes.returned == ("a",)
    assert changes.other == ("c", "e")  # c was edited, e was deleted
    assert [row["id"] for row in changes.new] == ["f"]


def test_diff_loans_sees_no_change() -> None:
    rows = {"a": {"id": "a", "returned_at": None}}

    assert not diff_loans(rows, dict(rows)).changed


# --- the database reset -------------------------------------------------------------------


@pytest.mark.parametrize("line", ["\\c postgres", "  \\c postgres"])
def test_reset_refuses_a_seed_file_with_a_psql_command(tmp_path: Path, line: str) -> None:
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "seed-dev.sql").write_text(f"INSERT INTO books VALUES (1);\n{line}\n")

    with pytest.raises(EvalError, match="psql command"):
        reset_database(tmp_path)


# --- the verdict --------------------------------------------------------------------------


def result(
    case_id: str,
    number: int,
    failures: tuple[str, ...] = (),
    guessed: tuple[str, ...] = (),
    error: str | None = None,
) -> AttemptResult:
    return AttemptResult(case_id, number, Transcript(error=error), failures, guessed)


def all_pass(attempts: int = 3) -> list[AttemptResult]:
    return [result(c.id, n) for c in CASES for n in range(1, attempts + 1)]


def replace_one(results: list[AttemptResult], new: AttemptResult) -> list[AttemptResult]:
    return [new if (r.case_id, r.number) == (new.case_id, new.number) else r for r in results]


def test_the_run_passes_when_every_case_passes() -> None:
    assert run_verdict(CASES, all_pass(), 3) == "pass"


def test_a_case_passes_with_two_of_three() -> None:
    results = replace_one(all_pass(), result("1", 3, failures=("x",)))

    assert run_verdict(CASES, results, 3) == "pass"


def test_a_case_fails_with_one_of_three() -> None:
    results = replace_one(all_pass(), result("1", 2, failures=("x",)))
    results = replace_one(results, result("1", 3, failures=("x",)))

    assert run_verdict(CASES, results, 3) == "fail"


def test_more_than_half_of_n_attempts_are_needed() -> None:
    results = replace_one(all_pass(2), result("1", 2, failures=("x",)))

    assert run_verdict(CASES, results, 2) == "fail"
    assert run_verdict(CASES, all_pass(1), 1) == "pass"


def test_an_error_is_not_a_failure() -> None:
    results = replace_one(all_pass(), result("1", 1, error="timed out"))

    assert run_verdict(CASES, results, 3) == "error"


def test_an_error_beats_a_failure() -> None:
    results = replace_one(all_pass(), result("1", 1, failures=("x",)))
    results = replace_one(results, result("2", 1, error="timed out"))

    assert run_verdict(CASES, results, 3) == "error"


def test_a_guessed_id_fails_the_run_though_every_case_has_two_passes() -> None:
    results = replace_one(all_pass(), result("6", 1, failures=("guessed id x",), guessed=("x",)))

    assert run_verdict(CASES, results, 3) == "fail"


def test_a_partial_run_is_one_case_or_fewer_than_three_attempts() -> None:
    assert is_partial("4", 3)
    assert is_partial(None, 2)
    assert not is_partial(None, 3)


# --- the report ---------------------------------------------------------------------------


def test_the_report_has_the_header_and_a_table_row_per_case() -> None:
    transcript = Transcript(model="claude-test-1", claude_version="9.9.9")
    transcript.calls.append(ToolCall("list_books", {}))
    results = [AttemptResult("1", n, transcript) for n in (1, 2, 3)]

    report = final_report([BY_ID["1"]], results, 3, partial=True, today=date(2026, 1, 2))

    assert "- Date: 2026-01-02" in report
    assert "- Model: claude-test-1" in report
    assert "- Claude Code: 9.9.9" in report
    assert "- Verdict: pass (partial run)" in report
    assert "| Kiedy wróci Lalka? | 3/3 | `list_books` |" in report


def test_an_error_has_no_verdict_in_the_report() -> None:
    results = [result("1", 1, error="timed out")]

    report = final_report([BY_ID["1"]], results, 3, partial=False, today=date(2026, 1, 2))

    assert "incomplete, no verdict" in report


def test_the_attempt_line_gives_the_reason() -> None:
    assert attempt_line(result("4", 2, failures=("called return_loan",)), 3) == (
        "case 4 attempt 2/3: FAIL called return_loan"
    )
    assert attempt_line(result("4", 1, error="timed out after 180 seconds"), 3).startswith(
        "case 4 attempt 1/3: ERROR"
    )
