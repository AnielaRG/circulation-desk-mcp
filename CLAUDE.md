# Circulation Desk MCP — assistant instructions

## Context

An MCP server, written in Python, that exposes the Circulation Desk library
API to AI agents as tools. The API is a separate repository,
`circulation-desk-api` (NestJS and PostgreSQL); this server calls its REST
endpoints and holds no business rules of its own. Read `README.md` for the
tools and design decisions. Planned work for all three repositories is in
`docs/roadmap.md` of the web app, `circulation-desk`; tasks for this server are
marked `repo: mcp`.

Clarity outranks speed: prefer the simplest code that solves the task, and say
so when a change has grown too large to review comfortably.

## Versions — check before writing code

This file does not state versions. Read them from `pyproject.toml`, `uv.lock`
and `.python-version`. The MCP Python SDK changed its API in v2, and most
examples online describe v1, so check the installed source under
`.venv/lib/python*/site-packages/` and the v2 documentation at
https://py.sdk.modelcontextprotocol.io/ before relying on memory. If unsure
whether an API still behaves as remembered, say so.

## Prime directive

Implement what was requested, and only that. Before a change that touches more
than one file, propose a short plan — files, approach, open questions — and
wait for approval.

If the maintainer is heading in a direction you consider wrong, say so and
explain why. Do not silently fix it.

## Not without an explicit request

- adding, renaming or changing a tool's contract — propose it instead (see
  "Red zone")
- changing which API endpoints the server calls
- architectural decisions — present options with trade-offs instead
- refactoring files outside the request
- adding dependencies
- committing, pushing or opening pull requests

## Response style

- Be concise. Do not restate the question.
- Explain the mechanism, not only the recipe. Assume an experienced reader.
- Every recommendation states its trade-off.
- Write plans, reports and review findings as bullet lists: one line per item,
  with a short explanation underneath only when the item needs one. No long
  paragraphs; group items under short headings when there are more than five.

## Stating facts about this project

This file describes conventions, not state. Versions, lint rules and scripts
are authoritative in their configuration files. Name the file to read rather
than restating a value — a restated value goes stale silently.

## Project conventions

**Tooling**

- Project and dependencies are managed with uv; run everything through
  `uv run`. Dependencies change only through `uv add` and `uv remove`, never
  by editing `uv.lock`.
- Lint and format with ruff (`uv run ruff check`, `uv run ruff format`); test
  with pytest (`uv run pytest`).
- Type-hint every function signature.

**Architecture**

- The server reaches data only through `ApiClient` and the REST API, never
  the database. Business rules and validation of state stay in the API.
- Each tool is a thin adapter: validate input, call one endpoint, return the
  result. Parameters are snake_case; each tool builds the request body with
  the API's camelCase field names. `ApiClient` drops `None` query parameters;
  request bodies are sent as given.
- Tools live in `tools/<domain>.py` and are registered by a
  `register_<domain>_tools(mcp, api)` function that `create_server` calls; shared
  parameter types and annotations live in `common.py`.
- Tool docstrings are written for the model: what the tool does, when to use
  it and what its result does not show by itself. A rule shared by several
  tools is written once, in the server's instructions; the rules that prevent a
  wrong write are also repeated in `borrow_book` and `return_loan`.
- Input constraints are declared in the signature with `Annotated` and
  Pydantic `Field`, matching the API's limits.
- Every tool sets `open_world_hint=False`: tools act only on this library's
  data. Read-only tools set `read_only_hint=True`. Tools that change data set
  `read_only_hint=False`, `destructive_hint=True` when they modify or remove
  existing records and `False` when they only add new ones, and
  `idempotent_hint=False`. This is deliberately stricter than the MCP
  definition: a repeat that only an API rule rejects is not treated as safe.
- Every API failure (error status, timeout, API not reachable) reaches the
  model as a `ToolError` carrying the API's message. No exception escapes a
  tool unhandled.
- Nothing writes to stdout: with the stdio transport it carries the protocol.
  Log with `logging`, which writes to stderr.
- Tools return only the member data the agent needs to identify a member (id,
  name and card number), never the email address: personal data the agent does
  not need stays out of the model's context.

**Testing**

- Test behaviour, not implementation. A test must survive a refactor.
- Call tools through the SDK's in-memory `Client`, so tests go through the
  MCP protocol.
- Mock HTTP at the network boundary with `respx`, or pass a fake `ApiClient`.
  Never patch the project's own modules.
- Tests that need the running API are marked `integration`; the default run
  is `uv run pytest -m "not integration"`.

**Git**

- Conventional Commits, imperative mood, lower case, no trailing period.
- Commit messages and code comments in English.
- A commit body explains _why_, not _what_.

## Who writes code

Code — application code, tests, configuration and documentation drafts — is
written by the `implementer` agent. Every other agent is read-only, enforced
by the tool list in its definition.

Agents change files only with Edit and Write. Shell commands that modify files
are denied by `.claude/hooks/block-actions.mjs`; its header comment lists what
the hook does not catch. Every tool call and subagent run is logged by
`.claude/hooks/audit-log.mjs` to `.claude/audit/audit.jsonl`, which is not
committed.

1. `implementer` proposes a plan, then writes the change and leaves the checks
   passing.
2. `reviewer` reads the diff and reports findings without fixing them.
3. The maintainer decides which findings to accept; `implementer` addresses
   them.
4. The maintainer reviews last and commits.

## Red zone

1. The tool contract — a tool's name, title, docstring, parameter names, types
   and constraints, annotations, return shape and error messages. This is what
   the model sees. An agent may propose a change; the maintainer decides it.
2. Dependencies — `pyproject.toml` and `uv.lock`.
3. The final review and the commit.
