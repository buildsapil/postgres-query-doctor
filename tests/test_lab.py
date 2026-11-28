import json

import psycopg
import pytest

from query_doctor import lab
from query_doctor.lab import Results, Verdict

SLOW_QUERY = "SELECT id, label FROM items WHERE group_id = 7 ORDER BY id"
GROUP_INDEX = "CREATE INDEX ON items (group_id)"


def index_names(conn: psycopg.Connection) -> list[str]:
    return [
        row[0] for row in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'items'")
    ]


def table_exists(conn: psycopg.Connection) -> bool:
    row = conn.execute("SELECT to_regclass('items') IS NOT NULL").fetchone()
    return row is not None and row[0]


def measurement(*samples_ms: float) -> lab.Measurement:
    return lab.Measurement(samples_ms, plan={}, rows=())


def test_helpful_index_is_faster_and_rolled_back(items: psycopg.Connection) -> None:
    comparison = lab.try_fix(items, SLOW_QUERY, [GROUP_INDEX], runs=3)

    assert comparison.verdict == Verdict.FASTER
    assert comparison.results == Results.IDENTICAL
    assert len(comparison.after.rows) == 200
    [index] = comparison.indexes
    assert index.name == "items_group_id_idx"
    assert index.size_bytes > 0
    assert index.usable
    assert "items_group_id_idx" in json.dumps(comparison.after.plan)
    assert index_names(items) == ["items_pkey"]


def test_equivalent_rewrite_returns_identical_rows(items: psycopg.Connection) -> None:
    rewrite = "SELECT id, label FROM items WHERE group_id IN (7) ORDER BY id"

    comparison = lab.try_fix(items, SLOW_QUERY, rewrite=rewrite, runs=1)

    assert comparison.results == Results.IDENTICAL


def test_rewrite_in_another_order_is_flagged(items: psycopg.Connection) -> None:
    rewrite = "SELECT id, label FROM items WHERE group_id = 7 ORDER BY id DESC"

    comparison = lab.try_fix(items, SLOW_QUERY, rewrite=rewrite, runs=1)

    assert comparison.results == Results.SAME_ROWS_DIFFERENT_ORDER


def test_rewrite_with_other_rows_is_flagged(items: psycopg.Connection) -> None:
    rewrite = "SELECT id, label FROM items WHERE group_id = 8 ORDER BY id"

    comparison = lab.try_fix(items, SLOW_QUERY, rewrite=rewrite, runs=1)

    assert comparison.results == Results.DIFFERENT_ROWS


def test_fix_must_be_a_create_index_statement(items: psycopg.Connection) -> None:
    with pytest.raises(ValueError, match="not a CREATE INDEX statement"):
        lab.try_fix(items, SLOW_QUERY, ["DROP TABLE items"], runs=1)

    assert table_exists(items)


def test_query_cannot_write(items: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        lab.measure(items, "DELETE FROM items", runs=1)

    assert items.execute("SELECT count(*) FROM items").fetchone() == (200000,)


@pytest.mark.parametrize(
    ("query", "index"),
    [
        ("SELECT 1; COMMIT; DROP TABLE items", GROUP_INDEX),
        (SLOW_QUERY, f"{GROUP_INDEX}; COMMIT; DROP TABLE items"),
    ],
)
def test_extra_statements_cannot_escape_the_rollback(
    items: psycopg.Connection, query: str, index: str
) -> None:
    with pytest.raises(psycopg.errors.SyntaxError, match="multiple commands"):
        lab.try_fix(items, query, [index], runs=1)

    assert table_exists(items)
    assert index_names(items) == ["items_pkey"]


def test_slow_query_is_cancelled_after_the_timeout(items: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.QueryCanceled):
        lab.measure(items, "SELECT pg_sleep(5)", runs=1, timeout_s=0.1)


def test_huge_results_are_refused(items: psycopg.Connection) -> None:
    with pytest.raises(ValueError, match="200,000 rows"):
        lab.measure(items, "SELECT * FROM items", runs=1)


def test_index_postgres_cannot_use_yet_makes_the_verdict_inconclusive(
    conn: psycopg.Connection,
) -> None:
    conn.execute("CREATE TABLE t (id int PRIMARY KEY, val int) WITH (fillfactor = 50)")
    conn.execute("INSERT INTO t SELECT g, g FROM generate_series(1, 1000) AS g")
    # An open snapshot keeps the old row versions alive, so updating `val` leaves "broken HOT
    # chains" behind. Postgres then won't use a new index on `val` inside the transaction that
    # built it.
    with psycopg.connect(f"dbname={conn.info.dbname}") as reader:
        reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        reader.execute("SELECT count(*) FROM t")
        conn.execute("UPDATE t SET val = val + 1")

        comparison = lab.try_fix(
            conn, "SELECT * FROM t WHERE val = 5", ["CREATE INDEX ON t (val)"], runs=1
        )

    assert not comparison.indexes[0].usable
    assert comparison.verdict == Verdict.INCONCLUSIVE


@pytest.mark.parametrize(
    ("before", "after", "verdict"),
    [
        ((100, 110, 120), (5, 6, 7), Verdict.FASTER),
        ((1.0, 1.1, 1.2), (0.5, 0.6, 0.7), Verdict.TOO_SMALL),
        ((5, 6, 7), (100, 110, 120), Verdict.SLOWER),
        ((100, 110, 120), (90, 105, 115), Verdict.NO_CLEAR_DIFFERENCE),
    ],
)
def test_verdict_needs_every_run_to_win(
    before: tuple[float, ...], after: tuple[float, ...], verdict: Verdict
) -> None:
    comparison = lab.Comparison(measurement(*before), measurement(*after))

    assert comparison.verdict == verdict


def test_rows_with_json_and_array_values_can_be_compared(items: psycopg.Connection) -> None:
    columns = "id, jsonb_build_object('group', group_id, 'tags', ARRAY['a', 'b']), ARRAY[id]"
    query = f"SELECT {columns} FROM items WHERE group_id = 7 ORDER BY id"

    comparison = lab.try_fix(items, query, rewrite=f"{query} DESC", runs=1)

    assert comparison.results == Results.SAME_ROWS_DIFFERENT_ORDER


def test_rewrite_can_use_a_trial_index(items: psycopg.Connection) -> None:
    rewrite = "SELECT id, label FROM items WHERE group_id IN (7) ORDER BY id"

    comparison = lab.try_fix(items, SLOW_QUERY, [GROUP_INDEX], rewrite=rewrite, runs=3)

    assert comparison.rewritten
    assert comparison.proven
    assert "items_group_id_idx" in json.dumps(comparison.after.plan)


def test_fix_needs_an_index_or_a_rewrite(items: psycopg.Connection) -> None:
    with pytest.raises(ValueError, match="at least one index or a rewrite"):
        lab.try_fix(items, SLOW_QUERY)


def test_explain_analyze_returns_the_text_plan(items: psycopg.Connection) -> None:
    plan = lab.explain_analyze(items, SLOW_QUERY)

    assert "Seq Scan on items" in plan
    assert "actual time=" in plan


def test_tables_in_lists_each_table_once(items: psycopg.Connection) -> None:
    query = "SELECT * FROM items a JOIN items b USING (id) WHERE a.group_id = 7"

    assert lab.tables_in(items, query) == ["items"]


@pytest.mark.parametrize(
    ("ratio", "text"), [(1.023, "1.02x"), (8.66, "8.7x"), (16501.6, "16,502x")]
)
def test_format_ratio_keeps_small_gains_readable(ratio: float, text: str) -> None:
    assert lab.format_ratio(ratio) == text


def test_format_ms_adds_decimals_below_a_millisecond() -> None:
    assert lab.format_ms(45.24) == "45.2 ms"
    assert lab.format_ms(43.7, 1204.1) == "43.7-1,204.1 ms"
    assert lab.format_ms(0.054, 0.061) == "0.05-0.06 ms"
