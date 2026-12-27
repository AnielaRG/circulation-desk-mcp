"""Verdicts and the text the run prints and saves."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from .cases import Case, LoanChanges
from .stream import Transcript

EXIT_CODES = {"pass": 0, "fail": 1, "error": 2}


@dataclass(frozen=True)
class AttemptResult:
    case_id: str
    number: int
    transcript: Transcript
    failures: tuple[str, ...] = ()
    guessed: tuple[str, ...] = ()
    changes: LoanChanges | None = None

    @property
    def error(self) -> str | None:
        return self.transcript.error

    @property
    def passed(self) -> bool:
        return self.error is None and not self.failures


def run_verdict(cases: Sequence[Case], results: Sequence[AttemptResult], attempts: int) -> str:
    """Return "error" if any attempt could not be judged, else "fail" or "pass".

    A case passes with more than half of its attempts passed (two of three).
    """
    if any(r.error for r in results):
        return "error"
    if any(r.guessed for r in results):
        return "fail"
    for case in cases:
        passed = sum(1 for r in results if r.case_id == case.id and r.passed)
        if passed * 2 <= attempts:
            return "fail"
    return "pass"


def is_partial(only_case: str | None, attempts: int) -> bool:
    return only_case is not None or attempts < 3


def attempt_line(result: AttemptResult, attempts: int) -> str:
    label = f"case {result.case_id} attempt {result.number}/{attempts}"
    if result.error:
        return f"{label}: ERROR {result.error}"
    if result.failures:
        return f"{label}: FAIL {'; '.join(result.failures)}"
    return f"{label}: pass"


def attempt_summary(case: Case, result: AttemptResult) -> str:
    """A readable account of one attempt, for the results directory."""
    t = result.transcript
    lines = [f"# Case {case.id}, attempt {result.number}", "", f"Question: {case.request}", ""]
    lines.append("## Tool calls")
    if not t.calls:
        lines.append("- none")
    for call in t.calls:
        status = " (error)" if call.is_error else ""
        lines.append(f"- `{call.name}` {call.input}{status}")
        lines.append(f"  - result: {call.result[:300]}")
    lines += ["", "## Result"]
    if result.error:
        lines.append(f"- error, no verdict: {result.error}")
    elif result.failures:
        lines.extend(f"- failed: {f}" for f in result.failures)
    else:
        lines.append("- passed")
    lines += ["", "## Final answer", "", t.answer or "(none)", ""]
    return "\n".join(lines)


def final_report(
    cases: Sequence[Case],
    results: Sequence[AttemptResult],
    attempts: int,
    partial: bool,
    today: date,
) -> str:
    """The date, model, version and verdict, then a Markdown table for the README."""
    verdict = run_verdict(cases, results, attempts)
    transcripts = [r.transcript for r in results]
    model = next((t.model for t in transcripts if t.model), "unknown")
    version = next((t.claude_version for t in transcripts if t.claude_version), "unknown")
    shown = (
        "incomplete, no verdict (an attempt ended in an error)" if verdict == "error" else verdict
    )
    lines = [
        f"- Date: {today.isoformat()}",
        f"- Model: {model}",
        f"- Claude Code: {version}",
        f"- Verdict: {shown}" + (" (partial run)" if partial else ""),
        "",
        "| Request | Passed attempts | Tools used |",
        "| --- | --- | --- |",
    ]
    for case in cases:
        mine = [r for r in results if r.case_id == case.id]
        passed = sum(1 for r in mine if r.passed)
        tools = sorted({c.name for r in mine for c in r.transcript.calls})
        used = ", ".join(f"`{t}`" for t in tools) or "none"
        lines.append(f"| {case.request} | {passed}/{attempts} | {used} |")
    return "\n".join(lines) + "\n"
