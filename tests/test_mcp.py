"""The MCP server, called the way an AI coding tool would call it (in-process, no subprocess)."""

import asyncio
from typing import Any

import psycopg
import pytest
from mcp import Client
from mcp.types import CallToolResult, TextContent

from query_doctor import mcp_server
from tests.scripted_model import ScriptedModel, answer, try_fix

SLOW_QUERY = "SELECT id, label FROM items WHERE group_id = 7 ORDER BY id"
GROUP_INDEX = "CREATE INDEX ON items (group_id)"


@pytest.fixture(autouse=True)
def sandbox(items: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"dbname={items.info.dbname}")


def call(tool: str, arguments: dict[str, Any]) -> tuple[CallToolResult, str]:
    async def go() -> CallToolResult:
        async with Client(mcp_server.server) as client:
            return await client.call_tool(tool, arguments)

    result = asyncio.run(go())
    text = "\n".join(part.text for part in result.content if isinstance(part, TextContent))
    return result, text


def test_offers_the_lab_the_context_and_the_doctor() -> None:
    async def names() -> set[str]:
        async with Client(mcp_server.server) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert asyncio.run(names()) == {"describe_query", "try_fix", "diagnose"}


def test_try_fix_measures_a_fix_and_leaves_nothing_behind(items: psycopg.Connection) -> None:
    result, text = call("try_fix", {"query": SLOW_QUERY, "indexes": [GROUP_INDEX]})

    assert not result.is_error
    assert "Index   items_group_id_idx" in text
    assert "Results identical" in text
    assert items.execute(
        "SELECT count(*) FROM pg_indexes WHERE tablename = 'items'"
    ).fetchone() == (1,)


def test_a_bad_fix_comes_back_as_an_error_the_agent_can_read() -> None:
    result, text = call("try_fix", {"query": SLOW_QUERY, "indexes": ["DROP TABLE items"]})

    assert result.is_error
    assert "not a CREATE INDEX statement" in text


def test_describe_query_shows_the_plan_and_tables() -> None:
    _, text = call("describe_query", {"query": SLOW_QUERY})

    assert "Seq Scan on items" in text
    assert "group_id integer" in text


def test_diagnose_runs_the_doctor(monkeypatch: pytest.MonkeyPatch) -> None:
    model = ScriptedModel(try_fix(indexes=[GROUP_INDEX]), answer(recommended_trial=1))
    monkeypatch.setattr(mcp_server, "model", lambda: model)

    _, text = call("diagnose", {"query": SLOW_QUERY})

    assert "Fix       trial 1" in text
    assert "CREATE INDEX ON items (group_id);" in text
