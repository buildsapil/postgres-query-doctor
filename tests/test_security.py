"""The public demo connects as a limited user that owns the demo tables but isn't a superuser.
It must still be able to run trials, and must not be able to reach outside the database."""

import uuid

import psycopg
import pytest
from psycopg import sql

from query_doctor import lab


def test_a_limited_user_can_run_trials_but_not_read_server_files(
    conn: psycopg.Connection,
) -> None:
    name = f"doctor_test_{uuid.uuid4().hex[:8]}"
    role = sql.Identifier(name)
    conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD 'test'").format(role))
    try:
        conn.execute(
            "CREATE TABLE items AS "
            "SELECT g AS id, g % 1000 AS group_id FROM generate_series(1, 200000) AS g"
        )
        conn.execute(sql.SQL("ALTER TABLE items OWNER TO {}").format(role))
        # Building an index also needs CREATE on the schema. On the demo the user gets it by
        # owning the database (see deploy/load-demo-data.sh).
        conn.execute(sql.SQL("GRANT CREATE ON SCHEMA public TO {}").format(role))
        conn.execute("ANALYZE items")
        limited_url = f"dbname={conn.info.dbname} user={name} password=test"

        with psycopg.connect(limited_url, autocommit=True) as limited:
            comparison = lab.try_fix(
                limited,
                "SELECT id FROM items WHERE group_id = 7 ORDER BY id",
                ["CREATE INDEX ON items (group_id)"],
                runs=1,
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                lab.measure(limited, "SELECT pg_read_file('/etc/hosts')", runs=1)

        assert comparison.indexes[0].name == "items_group_id_idx"
    finally:
        conn.execute(sql.SQL("DROP OWNED BY {}").format(role))
        conn.execute(sql.SQL("DROP ROLE {}").format(role))
