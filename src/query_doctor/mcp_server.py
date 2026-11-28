"""MCP server: lets AI coding tools (Claude Code, Cursor, ...) use the lab and the doctor.

The lab tool is the interesting one: a coding agent can propose its own fix and get it measured on
a sandbox, under the same rules as the doctor. The AI proposes; the lab proves.
"""

import os
import threading
from collections.abc import Generator
from contextlib import contextmanager

import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic_ai import AgentRunError, UserError
from pydantic_ai.models import Model

from query_doctor import context, doctor, lab, report

server = MCPServer(
    "query-doctor",
    instructions=(
        "Tools for slow PostgreSQL queries, run against the sandbox database in DATABASE_URL. "
        "Use describe_query to see the plan and table statistics, then try_fix to measure a fix "
        "(indexes and/or a rewrite) before recommending it: the lab times it for real, checks "
        "the rows didn't change, and rolls everything back. diagnose runs the AI doctor."
    ),
)

# Measurements share the machine, so they run one at a time to keep the timings honest.
lab_lock = threading.Lock()

# Every change is rolled back, so from the caller's side nothing is modified.
LAB_TOOL = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


@server.tool(annotations=LAB_TOOL)
def describe_query(query: str) -> str:
    """Show what a query does: its EXPLAIN ANALYZE plan, and for each table it reads, the row
    count, column statistics and existing indexes. Runs the query, read-only."""
    with lab_lock, failures_for_the_caller(), connect() as conn:
        return context.describe(conn, query)


@server.tool(annotations=LAB_TOOL)
def try_fix(query: str, indexes: list[str] | None = None, rewrite: str | None = None) -> str:
    """Measure a fix for a slow query on the sandbox, then undo it.

    Builds the indexes, times the query (or the rewrite) against the original over several runs,
    and checks the rows are identical. A fix only counts as faster when every run with it beats
    every run without it and it saves at least 1 ms. Everything is rolled back afterwards.

    Args:
        query: The slow query.
        indexes: CREATE INDEX statements to try.
        rewrite: A rewritten version of the query to compare against the original.
    """
    with lab_lock, failures_for_the_caller(), connect() as conn:
        return report.comparison(lab.try_fix(conn, query, indexes or [], rewrite))


@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def diagnose(query: str) -> str:
    """Let the AI doctor find a fix for a slow query and prove it in the lab. Takes from about
    ten seconds to a minute, and calls the model in QUERY_DOCTOR_MODEL (Gemini by default)."""
    with lab_lock, failures_for_the_caller(), connect() as conn:
        return report.diagnosis(doctor.diagnose(conn, query, model()))


@contextmanager
def failures_for_the_caller() -> Generator[None]:
    """Failures the calling agent can act on (bad SQL, a timeout, a missing API key) become tool
    errors it can read. Anything else stays a crash, with its details kept on the server."""
    try:
        yield
    except (psycopg.Error, ValueError, AgentRunError, UserError) as error:
        raise ToolError(str(error).strip()) from error


def connect() -> psycopg.Connection:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise ValueError("set DATABASE_URL to the sandbox database the lab should use")
    return psycopg.connect(url, autocommit=True)


def model() -> Model | str:
    return os.environ.get("QUERY_DOCTOR_MODEL", doctor.DEFAULT_MODEL)
