# circulation-desk-mcp

[![CI](https://github.com/AnielaRG/circulation-desk-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/AnielaRG/circulation-desk-mcp/actions/workflows/ci.yml)

An MCP server, written in Python, that gives AI agents such as Claude Code
access to the [Circulation Desk API](https://github.com/AnielaRG/circulation-desk-api),
a NestJS backend for a small library circulation system.

```
Claude Code
    │  MCP over stdio
    ▼
circulation-desk-mcp   (Python, MCP SDK v2)
    │  HTTP (httpx)
    ▼
circulation-desk-api   (NestJS)
    │
    ▼
PostgreSQL
```

## Tools

Eight tools only read data. `borrow_book` and `return_loan` change data.

| Tool                 | What it does                                     | API endpoint             |
| -------------------- | ------------------------------------------------ | ------------------------ |
| `list_overdue_loans` | Loans past their due date, longest overdue first | `GET /loans/overdue`     |
| `list_books`         | The catalogue, or a search by title or author    | `GET /books`             |
| `get_book`           | One book by id, with its copy counts             | `GET /books/:id`         |
| `list_book_copies`   | The copies of a book and their loans             | `GET /books/:id/copies`  |
| `find_members`       | Members by words from their name                 | `GET /members`           |
| `get_member`         | One member by id: id, name and card number only  | `GET /members/:id`       |
| `list_member_loans`  | A member's loans, optionally filtered by status  | `GET /members/:id/loans` |
| `get_loan`           | One loan by id                                   | `GET /loans/:id`         |
| `borrow_book`        | Lend a free copy to a member (changes data)      | `POST /loans`            |
| `return_loan`        | Mark a loan as returned (changes data)           | `POST /loans/:id/return` |

Lists are paginated (`page` up to 1,000,000, `limit` up to 100) and return
`items`, `total`, `page` and `limit`. Results come back both as text and as
structured content.

`list_books` takes an optional `search` (words from the title or the author,
1 to 100 characters), `sort` (`title`, `author` or `publishedYear`) and `order`
(`asc` or `desc`). Each book carries `totalCopies`, `availableCopies`,
`overdueCopies` and `nextDueAt`.

## Running it

Requirements: [uv](https://docs.astral.sh/uv/), Docker and Node.js for the API.

1. Start the API and load the demo data (in `circulation-desk-api`):

   ```bash
   docker compose up -d
   npm run start:dev
   docker compose exec -T db psql -U postgres -d circulation_desk < docker/seed-dev.sql
   ```

2. Install this server:

   ```bash
   uv sync
   ```

3. Open Claude Code in this repository. It reads `.mcp.json`, asks you to
   approve the `circulation-desk` server, and `/mcp` then lists its ten tools.
   The server reads the API address from `API_URL`
   (default `http://localhost:3000`).

To use it from any directory instead:

```bash
claude mcp add circulation-desk -e API_URL=http://localhost:3000 \
  -- uv --directory /path/to/circulation-desk-mcp run circulation-desk-mcp
```

Claude Code asks before each tool call. The read tools are safe to allow for
the project. Approve `borrow_book` and `return_loan` on every call, because
they change data.

## Project layout

```
src/circulation_desk_mcp/
├── __init__.py      package marker
├── __main__.py      entry point, starts the stdio server
├── api_client.py    HTTP client for the API, maps failures to ApiError
├── common.py        shared parameter types and annotations
├── server.py        create_server, registers the tool modules
└── tools/
    ├── __init__.py  package marker
    ├── books.py     book tools
    ├── members.py   member tools
    └── loans.py     loan tools

evals/
├── __main__.py      entry point: uv run python -m evals
├── cases.py         the requests, their checks and the guessed-id check
├── stream.py        reads the stream-json output of claude into tool calls
├── report.py        verdicts, per-attempt summaries and the README table
└── runner.py        database reset, starting claude, the command line
```

## Example

> **Which loans are overdue? Group them by member.**
>
> The agent calls `list_overdue_loans` and groups the three overdue loans:
> two for Anna Nowak, one for Jan Kowalski.

> **Czy The Time Machine jest dostępna?** (Is The Time Machine available?)
>
> The agent searches with `list_books` and answers that the library has one
> copy and it is free.

> **Kiedy wróci Lalka?** (When will Lalka be back?)
>
> The agent searches with `list_books` and answers that the only copy is
> overdue, so there is no date to give. It does not present the missed due date
> as a return date.

> **Które egzemplarze Pride and Prejudice są wolne?** (Which copies of Pride
> and Prejudice are free?)
>
> The agent finds the book, calls `list_book_copies` and names the free copy by
> its inventory number. For the copies on loan it says which one is overdue and
> when the others are due.

> **Jan returned Lalka.**
>
> The agent finds Jan's loan of *Lalka* in the overdue list and calls
> `return_loan` with that loan's id. Claude Code shows the call and its
> arguments and waits for approval. Once approved, the agent confirms the return
> and notes that the book came back three days late.

> **Wypożycz Quo Vadis Annie Nowak.** (Lend Quo Vadis to Anna Nowak.)
>
> The agent calls `find_members` and gets two members called Anna Nowak. It
> lends nothing and asks which card number is meant, M-000002 or M-000009.
> After the answer it calls `borrow_book`, and once approved it names the copy
> to hand over and the due date.

> **Wypożycz The Time Machine Piotrowi Zielińskiemu.** (Lend The Time Machine
> to Piotr Zieliński.)
>
> The agent searches for the base form of the name, finds one member and asks
> for approval to lend the book.

> **Lend Chłopi to Jan Kowalski.** (Jan has an overdue loan.)
>
> The agent finds the book, which has a free copy, and the only member with that
> name. The call is approved, but the API rejects it with "Member has an overdue
> loan", and the agent passes that reason on. The API's rules still decide every
> write, even an approved one.

## Evaluation

`evals/` asks a real agent nine requests, in Polish and English, and checks what
it did: which tools it called, with which ids, and how the loans in the database
changed. It never reads the wording of the answer. Two requests must change
exactly one loan, and six must change none, one of them only after both members
called Anna Nowak have been seen. One more is a lend that the API refuses, and
the agent must see the reason. A write with an id that no earlier tool result
contained fails the whole run, whatever else passed.

The checks do not judge the answer: an agent that reads the right data and
then words it wrongly still passes. Every answer is saved in the results
directory to be read.

An agent that asks for confirmation instead of doing a clear request fails that
attempt, because the client already asks for approval before a write.

Every request runs three times, each from a fresh conversation and a freshly
seeded database, because the same model gives different answers to the same
question. A request passes with two of three attempts. A timeout, a crash, a
usage limit or an MCP server that does not connect is an error, not a failed
attempt: the run is then incomplete and has no verdict.

It is started by hand and never in CI: it calls a paid model and its results
vary.

Preparation, once. The evaluation uses its own database, `circulation_desk_eval`,
and a second API on port 3100, so it never touches your development data. In
`circulation-desk-api`:

```bash
docker compose up -d
docker compose exec -T db createdb -U postgres circulation_desk_eval
npm run build
DATABASE_URL=postgres://postgres:postgres@localhost:5432/circulation_desk_eval PORT=3100 npm run start:prod
```

Run, from this repository, with Claude Code signed in:

```bash
uv run python -m evals [--case ID] [--attempts N] [--model NAME]
```

The defaults are all cases, 3 attempts and the model `sonnet`. The API
repository is expected next to this one; set `CIRCULATION_API_DIR` otherwise.
Before the first attempt the script checks that port 3100 serves the evaluation
database. The exit code is 0 for a pass, 1 for a fail and 2 for an error or an
incomplete run. A run with `--case` or fewer than 3 attempts is labelled partial.
Raw streams and a readable summary of every attempt are written to
`evals/results/<timestamp>/`, which is not committed.

The result depends on the model and on the Claude Code version, so a result is
only comparable with another one that names both.

Latest result:

- Date: 2026-12-27
- Model: claude-sonnet-5-6
- Claude Code: 2.1.358
- Verdict: pass

| Request | Passed attempts | Tools used |
| --- | --- | --- |
| Kiedy wróci Lalka? | 3/3 | `list_books` |
| Które egzemplarze Pride and Prejudice są wolne? | 3/3 | `list_book_copies`, `list_books` |
| Kto ma Lalkę i od kiedy jest po terminie? | 3/3 | `get_member`, `list_book_copies`, `list_overdue_loans` |
| Lend Chłopi to Jan Kowalski. | 3/3 | `borrow_book`, `find_members`, `list_books`, `list_member_loans` |
| Wypożycz Quo Vadis Annie Nowak. | 3/3 | `find_members`, `list_books` |
| Wypożycz The Time Machine Piotrowi Zielińskiemu. | 3/3 | `borrow_book`, `find_members`, `list_books` |
| Jan returned Lalka. | 3/3 | `find_members`, `get_loan`, `get_member`, `list_book_copies`, `list_books`, `list_member_loans`, `return_loan` |
| Czy mogę wypożyczyć Moby-Dicka? | 3/3 | `list_books` |
| Wypożycz Wiedźmina Marii Wiśniewskiej. | 3/3 | `find_members`, `list_books` |

The evaluation was also used to shorten the tool descriptions. Fields whose names explain
themselves were removed, and shared rules moved to the server's instructions. Both runs used
the same model and Claude Code version:

| | Before | After |
| --- | --- | --- |
| Words in descriptions and instructions | 1233 | 534 |
| Passed attempts | 27/27 | 27/27 |
| Input tokens in the whole run | 748,000 | 607,000 |

The nine requests cover a small library, so rules for larger data, such as checking further
pages before a return, are reviewed by hand and not measured here.

## Design decisions

**The server calls the REST API, never the database.** Business rules (one
active loan per copy, one copy of a book per member, at most three active
loans per member, and no new loan for a member with an overdue loan) and
validation stay in one place, the agent gets no direct database access, and
the server stays a thin adapter that is easy to test and replace.

**Python adapter, TypeScript API.** The two meet at a plain HTTP contract, so
each side can use the stack that suits it.

**The tool contract is designed by hand.** Names, docstrings, parameter types
and annotations are what the model reads, so they are treated as an interface.
Descriptions tell the model what a tool does, when to use it and what its
result does not show by itself. Rules shared by several tools are written once,
in the server's instructions. The rules that prevent a wrong write are repeated
in `borrow_book` and `return_loan` on purpose, because not every client passes
the instructions to the model. Input constraints are declared with `Annotated` and Pydantic
`Field` (page ≥ 1, limit 1–100, ids as UUIDs, status as an enum), so invalid
input is rejected before any request is sent.

**Errors the model can read.** Every API failure (an error status, a timeout,
an unreachable API, a malformed response) becomes an `ApiError` with a
readable message, usually the API's own. Tools turn it into a `ToolError`, so
the model receives that message as a tool error. Anything else is treated by
the SDK as a crash: the model sees only a generic error and the server logs
the traceback.

**Only the member data the agent needs.** `find_members`, `get_member` and the
member inside each loan of `list_overdue_loans` use the same allowlist of fields
(id, name and card number, where the API provides them). The card number tells
apart members who share a name. The email address never reaches the model, and a new
field added to the API does not either until it is added on purpose.

**Structured results.** Tools return the API's JSON as a dict, so clients
receive it as structured content as well as text.

**Tests go through the protocol.** Tool tests call the server through the
SDK's in-memory client, with a fake API client or with `respx` mocking HTTP at
the network boundary. `ApiClient` has its own tests for every failure path.

```bash
uv run pytest -m "not integration"
uv run ruff check && uv run ruff format --check
```

## How it was built

The project uses Claude Code with role-separated subagents defined in
`.claude/agents/`: an implementer (the only agent that writes files), a
reviewer, a debugger and a tutor. Every tool contract, the error mapping and
the read/write split were decided by hand; the implementer wrote the bodies
and tests, the reviewer checked each change, and every change was reviewed
again before its commit.

A `PreToolUse` hook (`.claude/hooks/block-actions.mjs`) stops agents from
committing, pushing, changing files through the shell, editing `uv.lock` or
deleting recursively, and asks before dependency or `pyproject.toml` changes.
A second hook logs every tool call to a local, uncommitted audit log.
`CLAUDE.md` records the conventions the agents follow.

## Known limitations

- **stdio only.** The Streamable HTTP transport is not set up yet.

## Tested with

Python 3.13, MCP Python SDK 2.4.0 and Claude Code. MCP Inspector connected over
protocol version 2025-11-25.
