"""The measuring lab: time a query before and after a fix, and check the results still match.

Every trial runs in a transaction that is always rolled back, so the database ends up exactly as
it started. Only point it at a sandbox copy: a trial index blocks writes to its table while the
trial runs. All code that runs the user's SQL lives in this module, behind those safeguards.
"""

import os
import re
import statistics
import time
from collections import Counter
from collections.abc import Generator, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import psycopg
from psycopg import sql
from psycopg.abc import Query

DEFAULT_RUNS = 5
# How long any one statement may run. A public demo sets it lower, so one heavy query can't hold
# the lab for long.
DEFAULT_TIMEOUT_S = float(os.environ.get("QUERY_DOCTOR_TIMEOUT_S", "60"))
MAX_ROWS = 100_000
# Smaller gains aren't worth an index, and are too close to timing noise to prove.
MIN_SAVING_MS = 1.0

_CREATE_INDEX = re.compile(r"\s*CREATE\s+(UNIQUE\s+)?INDEX\s", re.IGNORECASE)

type Row = tuple[Any, ...]


class Results(StrEnum):
    IDENTICAL = "identical"
    SAME_ROWS_DIFFERENT_ORDER = "same rows, different order"
    DIFFERENT_ROWS = "different rows"


class Verdict(StrEnum):
    FASTER = "faster"
    TOO_SMALL = "too small to matter"
    SLOWER = "slower"
    NO_CLEAR_DIFFERENCE = "no clear difference"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class Measurement:
    """Timed runs of one query, plus the rows it returned."""

    samples_ms: tuple[float, ...]  # planning + execution time of each run
    plan: dict[str, Any]  # EXPLAIN (ANALYZE, FORMAT JSON) output of the last run
    rows: tuple[Row, ...] = field(repr=False)

    @property
    def median_ms(self) -> float:
        return statistics.median(self.samples_ms)


@dataclass(frozen=True)
class TrialIndex:
    name: str
    size_bytes: int
    build_ms: float
    # False when the table has recently updated rows: Postgres then won't use a new index until
    # the transaction that built it has ended, so the trial can't measure it.
    usable: bool


@dataclass(frozen=True)
class Comparison:
    before: Measurement
    after: Measurement
    indexes: tuple[TrialIndex, ...] = ()
    rewritten: bool = False

    @property
    def speedup(self) -> float:
        return self.before.median_ms / self.after.median_ms

    @property
    def results(self) -> Results:
        return compare_rows(self.before.rows, self.after.rows)

    @property
    def verdict(self) -> Verdict:
        if not all(index.usable for index in self.indexes):
            return Verdict.INCONCLUSIVE
        # Only call a winner when every run of one side beat every run of the other.
        if max(self.after.samples_ms) < min(self.before.samples_ms):
            saving_ms = self.before.median_ms - self.after.median_ms
            return Verdict.FASTER if saving_ms >= MIN_SAVING_MS else Verdict.TOO_SMALL
        if min(self.after.samples_ms) > max(self.before.samples_ms):
            return Verdict.SLOWER
        return Verdict.NO_CLEAR_DIFFERENCE

    @property
    def proven(self) -> bool:
        """Faster, and the rows didn't change: the only kind of fix worth recommending."""
        return self.verdict == Verdict.FASTER and self.results == Results.IDENTICAL


def measure(
    conn: psycopg.Connection,
    query: str,
    runs: int = DEFAULT_RUNS,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> Measurement:
    """Time a query on its own, in a read-only transaction."""
    with _read_only(conn, timeout_s):
        return _timed_runs(conn, query, runs)


def try_fix(
    conn: psycopg.Connection,
    query: str,
    indexes: Sequence[str] = (),
    rewrite: str | None = None,
    runs: int = DEFAULT_RUNS,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> Comparison:
    """Time the query, apply the fix, time it again, and roll the fix back.

    A fix is trial indexes, a rewritten query, or both (a rewrite that needs a new index).
    """
    if not indexes and rewrite is None:
        raise ValueError("a fix needs at least one index or a rewrite")
    for statement in indexes:
        if not _CREATE_INDEX.match(statement):
            raise ValueError(f"not a CREATE INDEX statement: {statement}")

    before = measure(conn, query, runs, timeout_s)
    with _rolled_back(conn, timeout_s):
        built = tuple(_build_index(conn, statement) for statement in indexes)
        conn.execute("SET TRANSACTION READ ONLY")  # From here on the query can't change anything.
        after = _timed_runs(conn, query if rewrite is None else rewrite, runs)
    return Comparison(before, after, built, rewritten=rewrite is not None)


def explain_analyze(
    conn: psycopg.Connection, query: str, timeout_s: float = DEFAULT_TIMEOUT_S
) -> str:
    """The query's plan with real row counts and timings, in Postgres's usual text format."""
    with _read_only(conn, timeout_s):
        explain = sql.SQL("EXPLAIN (ANALYZE, BUFFERS) {}").format(_user_sql(query))
        _execute(conn, explain)  # Warm-up, so the timings aren't from a cold cache.
        return "\n".join(row[0] for row in _execute(conn, explain))


def tables_in(
    conn: psycopg.Connection, query: str, timeout_s: float = DEFAULT_TIMEOUT_S
) -> list[str]:
    """The tables a query reads, from its plan (planned only, not run)."""
    with _read_only(conn, timeout_s):
        explain = sql.SQL("EXPLAIN (FORMAT JSON) {}").format(_user_sql(query))
        plan = _execute(conn, explain).fetchall()[0][0][0]["Plan"]
    return list(dict.fromkeys(_relations(plan)))


def scans(plan: dict[str, Any]) -> Iterator[str]:
    """How each table is read, e.g. 'Seq Scan on votes' or 'Index Scan on votes using ...'."""
    if "Relation Name" in plan or "Index Name" in plan:
        on = f" on {plan['Relation Name']}" if "Relation Name" in plan else ""
        using = f" using {plan['Index Name']}" if "Index Name" in plan else ""
        yield f"{plan['Node Type']}{on}{using}"
    for child in plan.get("Plans", []):
        yield from scans(child)


def format_ms(*values_ms: float) -> str:
    """'45.2 ms', '43.7-46.1 ms', '0.05 ms': two decimals only below a millisecond."""
    decimals = 2 if max(values_ms) < 1 else 1
    return "-".join(f"{value:,.{decimals}f}" for value in values_ms) + " ms"


def format_ratio(ratio: float) -> str:
    """'1.02x', '8.7x', '16,502x': enough digits to tell small gains apart, few for big ones."""
    if ratio < 1.1:
        return f"{ratio:.2f}x"
    return f"{ratio:.1f}x" if ratio < 100 else f"{ratio:,.0f}x"


def compare_rows(before: Sequence[Row], after: Sequence[Row]) -> Results:
    if before == after:
        return Results.IDENTICAL
    if Counter(before) == Counter(after):
        return Results.SAME_ROWS_DIFFERENT_ORDER
    return Results.DIFFERENT_ROWS


@contextmanager
def _rolled_back(conn: psycopg.Connection, timeout_s: float) -> Generator[None]:
    with conn.transaction(force_rollback=True):
        conn.execute(
            "SELECT set_config('statement_timeout', %s, true)", [f"{int(timeout_s * 1000)}ms"]
        )
        yield


@contextmanager
def _read_only(conn: psycopg.Connection, timeout_s: float) -> Generator[None]:
    with _rolled_back(conn, timeout_s):
        conn.execute("SET TRANSACTION READ ONLY")
        yield


def _user_sql(query: str) -> sql.SQL:
    # The user's SQL is meant to run as-is; the transaction safeguards are what contain it.
    return sql.SQL(query)  # pyright: ignore[reportArgumentType]


def _execute(conn: psycopg.Connection, query: Query) -> psycopg.Cursor[Any]:
    # A prepared statement makes Postgres refuse more than one statement. Without it, a query
    # like "SELECT 1; COMMIT; DROP TABLE posts" would commit its way out of the rollback.
    return conn.execute(query, prepare=True)


def _timed_runs(conn: psycopg.Connection, query: str, runs: int) -> Measurement:
    # SERIALIZE counts the work of turning rows into output, like a real client would cause.
    explain = sql.SQL("EXPLAIN (ANALYZE, TIMING OFF, SERIALIZE, FORMAT JSON) {}").format(
        _user_sql(query)
    )
    # The first run only warms the cache, so it isn't counted.
    plans = [_execute(conn, explain).fetchall()[0][0][0] for _ in range(runs + 1)]
    samples = tuple(plan["Planning Time"] + plan["Execution Time"] for plan in plans[1:])
    plan = plans[-1]

    row_count = plan["Plan"]["Actual Rows"]
    if row_count > MAX_ROWS:
        raise ValueError(
            f"query returns {row_count:,.0f} rows; the lab compares at most {MAX_ROWS:,}"
        )
    rows = tuple(_freeze(row) for row in _execute(conn, _user_sql(query)).fetchall())
    return Measurement(samples, plan, rows)


def _build_index(conn: psycopg.Connection, statement: str) -> TrialIndex:
    existing = [row[0] for row in conn.execute("SELECT indexrelid FROM pg_index")]
    started = time.perf_counter()
    _execute(conn, _user_sql(statement))
    build_ms = (time.perf_counter() - started) * 1000

    created = conn.execute(
        """
        SELECT indexrelid::regclass::text, pg_relation_size(indexrelid), NOT indcheckxmin
        FROM pg_index WHERE indexrelid <> ALL(%s)
        """,
        [existing],
    ).fetchall()
    if len(created) != 1:
        raise ValueError(f"statement did not create exactly one index: {statement}")
    name, size_bytes, usable = created[0]
    return TrialIndex(name, size_bytes, build_ms, usable)


def _relations(plan: dict[str, Any]) -> Iterator[str]:
    if "Relation Name" in plan:
        yield plan["Relation Name"]
    for child in plan.get("Plans", []):
        yield from _relations(child)


def _freeze(value: Any) -> Any:
    """Make a row hashable so rows can be counted: JSON objects and arrays become tuples."""
    if isinstance(value, list | tuple):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, dict):
        return tuple(sorted((key, _freeze(item)) for key, item in value.items()))
    return value
