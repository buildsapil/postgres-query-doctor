"""What the doctor sees before it starts: the query, its plan, and the tables it reads.

Gathered by plain code, not by the model, so the agent starts with everything it needs and
spends its model calls on testing fixes.
"""

import psycopg

from query_doctor import lab


def describe(conn: psycopg.Connection, query: str) -> str:
    tables = "\n\n".join(describe_table(conn, table) for table in lab.tables_in(conn, query))
    return "\n\n".join(
        [
            f"Slow query:\n{query.strip()}",
            f"Plan (EXPLAIN ANALYZE):\n{lab.explain_analyze(conn, query)}",
            f"Tables it reads:\n{tables}",
        ]
    )


def describe_table(conn: psycopg.Connection, table: str) -> str:
    """Row count, size, column statistics and existing indexes of one table."""
    info = conn.execute(
        "SELECT reltuples::bigint, pg_size_pretty(pg_total_relation_size(oid)) "
        "FROM pg_class WHERE oid = %s::regclass",
        [table],
    ).fetchone()
    assert info is not None  # The planner just read this table, so it exists.
    rows, size = info
    columns = conn.execute(
        """
        SELECT a.attname, format_type(a.atttypid, a.atttypmod), s.null_frac, s.n_distinct
        FROM pg_attribute AS a
        JOIN pg_class AS c ON c.oid = a.attrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        LEFT JOIN pg_stats AS s
            ON (s.schemaname, s.tablename, s.attname) = (n.nspname, c.relname, a.attname)
        WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum
        """,
        [table],
    ).fetchall()
    indexes = conn.execute(
        "SELECT pg_get_indexdef(indexrelid) FROM pg_index WHERE indrelid = %s::regclass "
        "ORDER BY indexrelid",
        [table],
    ).fetchall()

    row_count = f"~{rows:,} rows" if rows >= 0 else "row count unknown (never analyzed)"
    lines = [f"{table}: {row_count}, {size}", "  columns:"]
    lines += [
        f"    {name} {pg_type}: {column_stats(null_frac, n_distinct, rows)}"
        for name, pg_type, null_frac, n_distinct in columns
    ]
    lines.append("  indexes:")
    lines += [f"    {definition}" for (definition,) in indexes] or ["    (none)"]
    return "\n".join(lines)


def column_stats(null_frac: float | None, n_distinct: float | None, rows: int) -> str:
    if null_frac is None or n_distinct is None:
        return "no statistics"
    # Postgres stores n_distinct as a negative fraction of the row count when it grows with
    # the table; -1 means every value is different.
    if n_distinct == -1:
        stats = ["unique"]
    else:
        distinct = -n_distinct * rows if n_distinct < 0 else n_distinct
        stats = [f"~{distinct:,.0f} distinct values"]
    if null_frac > 0:
        stats.append(f"{null_frac:.1%} null")
    return ", ".join(stats)
