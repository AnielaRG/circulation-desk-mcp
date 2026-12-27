"""Run the cases against a real agent. Everything that touches Docker, claude or HTTP is here."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

from .cases import CASES, Case, diff_loans, evaluate
from .report import (
    EXIT_CODES,
    AttemptResult,
    attempt_line,
    attempt_summary,
    final_report,
    is_partial,
    run_verdict,
)
from .stream import SERVER_NAME, Transcript, parse_stream

# The only database this script touches, and the second API that serves it.
DB_NAME = "circulation_desk_eval"
API_URL = "http://localhost:3100"

ROOT = Path(__file__).resolve().parent.parent
API_DIR = Path(os.environ.get("CIRCULATION_API_DIR") or ROOT.parent / "circulation-desk-api")
RESULTS_DIR = ROOT / "evals" / "results"
TIMEOUT_SECONDS = 180


class EvalError(Exception):
    """The environment is not ready, so nothing can be judged."""


def psql(sql: str) -> str:
    """Run SQL in the evaluation database through the API's Docker container."""
    command = [
        *("docker", "compose", "exec", "-T", "db"),
        *("psql", "-v", "ON_ERROR_STOP=1", "-q", "-At", "-U", "postgres", "-d", DB_NAME),
    ]
    try:
        done = subprocess.run(
            command, cwd=API_DIR, input=sql, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EvalError(f"could not run psql in {API_DIR}: {e}") from e
    if done.returncode != 0:
        raise EvalError(f"psql failed: {done.stderr.strip()}")
    return done.stdout


def check_eval_api() -> None:
    """Prove that the API on port 3100 serves the evaluation database."""
    marker = str(uuid.uuid4())
    psql(
        "INSERT INTO books (id, isbn, title, author) "
        f"VALUES ('{marker}', 'm-{marker[:12]}', 'eval marker', 'eval');"
    )
    try:
        response = httpx.get(f"{API_URL}/books/{marker}", timeout=10)
    except httpx.HTTPError as e:
        raise EvalError(f"the API on {API_URL} is not reachable ({e}); see the README") from e
    if response.status_code != 200 or marker not in response.text:
        raise EvalError(f"the API on {API_URL} does not serve the {DB_NAME} database")


def reset_database(api_dir: Path = API_DIR) -> None:
    seed = api_dir / "docker" / "seed-dev.sql"
    try:
        seed_sql = seed.read_text(encoding="utf-8")
    except OSError as e:
        raise EvalError(f"cannot read the seed file: {e}") from e
    # A psql command such as \c could switch to another database, so the rest of the seed
    # would run there. A seed file that has one is not run at all.
    if any(line.lstrip().startswith("\\") for line in seed_sql.splitlines()):
        raise EvalError(f"the seed file {seed} contains a psql command (a line starting with \\)")
    psql("TRUNCATE loans, copies, members, books;\n" + seed_sql)


def snapshot_loans() -> dict[str, dict[str, Any]]:
    out = psql("SELECT coalesce(json_agg(row_to_json(l)), '[]'::json) FROM loans l;")
    return {row["id"]: row for row in json.loads(out)}


def run_agent(question: str, model: str, raw_path: Path) -> Transcript:
    """Ask the agent in a fresh, empty directory. The raw stream is written to raw_path."""
    mcp_config = {
        "mcpServers": {
            SERVER_NAME: {
                "command": "uv",
                "args": ["--directory", str(ROOT), "run", "circulation-desk-mcp"],
                "env": {"API_URL": API_URL},
            }
        }
    }
    # The question goes through stdin: the options below take lists and would swallow it.
    command = [
        *("claude", "-p", "--output-format", "stream-json", "--verbose", "--model", model),
        *("--strict-mcp-config", "--mcp-config", json.dumps(mcp_config)),
        *("--setting-sources", "", "--tools", ""),
        *("--allowedTools", f"mcp__{SERVER_NAME}", "--no-session-persistence"),
    ]
    timed_out = False
    returncode = 0
    with (
        tempfile.TemporaryDirectory() as workdir,
        raw_path.open("w", encoding="utf-8") as out,
        raw_path.with_suffix(".stderr").open("w", encoding="utf-8") as err,
    ):
        try:
            done = subprocess.run(
                command,
                input=question,
                text=True,
                encoding="utf-8",
                stdout=out,
                stderr=err,
                cwd=workdir,
                timeout=TIMEOUT_SECONDS,
            )
            returncode = done.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
        except OSError as e:
            return Transcript(error=f"could not start claude: {e}")
    transcript = parse_stream(raw_path.read_text(encoding="utf-8").splitlines())
    if timed_out:
        transcript.error = f"timed out after {TIMEOUT_SECONDS} seconds"
    elif transcript.error is None and returncode != 0:
        transcript.error = f"claude exited with code {returncode}"
    return transcript


def run_attempt(case: Case, number: int, model: str, directory: Path) -> AttemptResult:
    reset_database()
    before = snapshot_loans()
    transcript = run_agent(case.request, model, directory / f"case-{case.id}-{number}.jsonl")
    if transcript.error:
        return AttemptResult(case.id, number, transcript)
    changes = diff_loans(before, snapshot_loans())
    evaluation = evaluate(case, transcript.calls, changes)
    return AttemptResult(
        case.id, number, transcript, evaluation.failures, evaluation.guessed, changes
    )


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m evals", description="Evaluate the agent.")
    parser.add_argument("--case", choices=[c.id for c in CASES], help="run only this case")
    parser.add_argument("--attempts", type=int, default=3, help="attempts per case (default 3)")
    parser.add_argument("--model", default="sonnet", help="model alias or name (default sonnet)")
    args = parser.parse_args(argv)
    if args.attempts < 1:
        parser.error("--attempts must be at least 1")
    return args


def run(args: argparse.Namespace) -> int:
    cases = [c for c in CASES if args.case in (None, c.id)]
    check_eval_api()
    directory = RESULTS_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
    directory.mkdir(parents=True)
    results: list[AttemptResult] = []
    for case in cases:
        for number in range(1, args.attempts + 1):
            result = run_attempt(case, number, args.model, directory)
            results.append(result)
            print(attempt_line(result, args.attempts), flush=True)
            summary = attempt_summary(case, result)
            (directory / f"case-{case.id}-{number}.md").write_text(summary, encoding="utf-8")
            if result.error:
                break  # the run is incomplete; more attempts would not change that
        if results and results[-1].error:
            break
    partial = is_partial(args.case, args.attempts)
    report = final_report(cases, results, args.attempts, partial, date.today())
    (directory / "summary.md").write_text(report, encoding="utf-8")
    print(f"\n{report}\nResults: {directory}")
    return EXIT_CODES[run_verdict(cases, results, args.attempts)]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not API_DIR.is_dir():
        print(
            f"The API repository {API_DIR} does not exist; set CIRCULATION_API_DIR.",
            file=sys.stderr,
        )
        return EXIT_CODES["error"]
    try:
        return run(args)
    except EvalError as e:
        print(f"Evaluation not run: {e}", file=sys.stderr)
        return EXIT_CODES["error"]
