import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql

# Host, user and password come from the standard PG* environment variables (defaults: local socket).
ADMIN_CONNINFO = "dbname=postgres"


@pytest.fixture(scope="module")
def conn() -> Iterator[psycopg.Connection]:
    """A connection to a brand-new database, shared by one test file and dropped after it."""
    name = f"query_doctor_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(ADMIN_CONNINFO, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(f"dbname={name}", autocommit=True) as connection:
            yield connection
    finally:
        with psycopg.connect(ADMIN_CONNINFO, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="module")
def items(conn: psycopg.Connection) -> psycopg.Connection:
    """200,000 rows in 1,000 groups, with no index on group_id: filtering on it reads them all."""
    conn.execute(
        """
        CREATE TABLE items AS
        SELECT g AS id, g % 1000 AS group_id, md5(g::text) AS label
        FROM generate_series(1, 200000) AS g
        """
    )
    conn.execute("ALTER TABLE items ADD PRIMARY KEY (id)")
    conn.execute("ANALYZE items")
    return conn
