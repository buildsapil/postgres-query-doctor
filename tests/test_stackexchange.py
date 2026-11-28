from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from query_doctor import stackexchange

FIXTURES = Path(__file__).parent / "fixtures" / "stackexchange"


def load_all(conn: psycopg.Connection) -> dict[str, int]:
    return {
        table.name: stackexchange.load_table(conn, table, FIXTURES)
        for table in stackexchange.TABLES
    }


@pytest.mark.parametrize(
    ("xml_name", "column_name"),
    [("Id", "id"), ("PostTypeId", "post_type_id"), ("RevisionGUID", "revision_guid")],
)
def test_snake_case(xml_name: str, column_name: str) -> None:
    assert stackexchange.snake_case(xml_name) == column_name


def test_iter_rows_turns_missing_attributes_into_none() -> None:
    rows = list(stackexchange.iter_rows(FIXTURES / "Tags.xml", ["Id", "TagName", "WikiPostId"]))

    assert rows == [("1", "mysql", "2666"), ("2", "innodb", None)]


def test_load_table_loads_every_row(conn: psycopg.Connection) -> None:
    loaded = load_all(conn)

    for table in stackexchange.TABLES:
        count_sql = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table.name))
        row = conn.execute(count_sql).fetchone()
        assert row is not None
        assert row[0] == loaded[table.name]
    assert loaded == {
        "users": 2,
        "posts": 2,
        "votes": 3,
        "comments": 1,
        "badges": 2,
        "post_history": 1,
        "post_links": 1,
        "tags": 2,
    }


def test_load_table_converts_values_to_column_types(conn: psycopg.Connection) -> None:
    load_all(conn)

    post = conn.execute(
        "SELECT body, tags, creation_date, owner_user_id, view_count FROM posts WHERE id = 1"
    ).fetchone()
    assert post == (
        "<p>Line one</p>\n<p>Tab\tand \\backslash</p>",
        "<mysql><innodb>",
        datetime(2011, 1, 3, 20, 46, 2, 927000, tzinfo=UTC),
        8,
        5405,
    )
    answer = conn.execute("SELECT owner_user_id, view_count FROM posts WHERE id = 2").fetchone()
    assert answer == (None, None)
    badges = conn.execute("SELECT tag_based FROM badges ORDER BY id").fetchall()
    assert badges == [(False,), (True,)]


def test_load_table_creates_only_primary_keys(conn: psycopg.Connection) -> None:
    load_all(conn)

    indexes = conn.execute(
        "SELECT tablename, indexname FROM pg_indexes WHERE schemaname = 'public' ORDER BY 1"
    ).fetchall()
    assert indexes == sorted((table.name, f"{table.name}_pkey") for table in stackexchange.TABLES)


def test_load_table_replaces_an_existing_table(conn: psycopg.Connection) -> None:
    votes = next(table for table in stackexchange.TABLES if table.name == "votes")

    stackexchange.load_table(conn, votes, FIXTURES)
    stackexchange.load_table(conn, votes, FIXTURES)

    row = conn.execute("SELECT count(*) FROM votes").fetchone()
    assert row == (3,)
