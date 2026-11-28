"""The scorecard: ask each system to fix every benchmark query, let the lab judge each fix the same
way, and summarize.

Systems:
  reference  the fix written by hand for each case: the ceiling
  dexter     Dexter, a popular automatic index advisor that tests indexes with HypoPG estimates
  plain      plain AI advice: the doctor's model and context, one answer, no lab
  doctor     the doctor
"""

import json
import re
import statistics
import subprocess
import time
import tomllib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field, replace
from enum import StrEnum
from pathlib import Path

import psycopg
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelHTTPError, ToolOutput
from pydantic_ai.models import Model

from query_doctor import context, doctor, lab

MIN_SPEEDUP = 2.0  # A fix only counts as a fix if it makes the query at least this much faster.


@dataclass(frozen=True)
class Fix:
    indexes: tuple[str, ...] = ()
    rewrite: str | None = None

    @property
    def empty(self) -> bool:
        return not self.indexes and self.rewrite is None


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    query: str
    variant: str | None = None  # The same query with other values, to catch one-value fixes.
    reference: Fix | None = None
    control: bool = False  # Already fine: the right answer is to change nothing.


@dataclass(frozen=True)
class Suggestion:
    """What a system proposed, and what it cost to get the answer."""

    fix: Fix
    model_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0


type System = Callable[[psycopg.Connection, Case], Suggestion]


class Outcome(StrEnum):
    FIXED = "fixed"
    ONE_VALUE_ONLY = "helps only these values"
    NOT_ENOUGH = "not faster enough"
    WRONG_ROWS = "wrong rows"
    NO_FIX = "no fix suggested"
    FIX_FAILED = "fix failed to run"
    SYSTEM_FAILED = "system failed"
    LEFT_ALONE = "left alone"
    UNNEEDED = "unneeded change"


@dataclass(frozen=True)
class Record:
    """One system's answer to one case, as judged by the lab."""

    case: str
    system: str
    control: bool
    outcome: Outcome
    indexes: list[str] = field(default_factory=list)
    rewrite: str | None = None
    speedup: float | None = None
    variant_speedup: float | None = None
    index_mb: float = 0.0
    model_calls: int = 0
    tokens: int = 0
    seconds: float = 0.0
    error: str | None = None


def load_cases(path: Path) -> list[Case]:
    cases = []
    for raw in tomllib.loads(path.read_text())["case"]:
        reference = raw.get("reference")
        cases.append(
            Case(
                id=raw["id"],
                title=raw["title"],
                query=raw["query"].strip(),
                variant=raw["variant"].strip() if "variant" in raw else None,
                reference=Fix(tuple(reference.get("indexes", ())), reference.get("rewrite"))
                if reference
                else None,
                control=raw.get("control", False),
            )
        )
    ids = [case.id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("case ids must be unique")
    for case in cases:
        if case.control == (case.reference is not None):
            raise ValueError(f"{case.id}: give a reference fix, or mark it as a control, not both")
    return cases


# --- The systems -------------------------------------------------------------------------------


def reference(conn: psycopg.Connection, case: Case) -> Suggestion:
    return Suggestion(case.reference or Fix())


def dexter(conn: psycopg.Connection, case: Case) -> Suggestion:
    started = time.perf_counter()
    output = subprocess.run(
        ["dexter", "-d", conn.info.dsn, "-s", case.query],
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
    ).stdout
    return Suggestion(parse_dexter(output), seconds=time.perf_counter() - started)


def parse_dexter(output: str) -> Fix:
    """Dexter prints one 'Index found: public.posts (owner_user_id)' line per suggestion."""
    found = re.findall(r"^Index found: (\S+) \((.+)\)$", output, re.MULTILINE)
    return Fix(tuple(f"CREATE INDEX ON {table} ({columns})" for table, columns in found))


class PlainFix(BaseModel):
    indexes: list[str] = Field(description="CREATE INDEX statements to add; empty for none.")
    rewrite: str | None = Field(description="The full rewritten query, or null to keep it as is.")


plain_agent = Agent(
    output_type=ToolOutput(PlainFix, name="give_fix"),
    instructions=f"""\
You are a PostgreSQL performance expert. You get a slow query, its EXPLAIN ANALYZE plan and the
tables it reads. Suggest the one fix you would recommend: CREATE INDEX statements, a rewritten
query, or both. If the query is already about as fast as it can be, suggest nothing.

{doctor.GOOD_FIXES}""",
    retries=3,
)


def plain(model: Model | str) -> System:
    def suggest(conn: psycopg.Connection, case: Case) -> Suggestion:
        started = time.perf_counter()
        run = plain_agent.run_sync(context.describe(conn, case.query), model=model)
        fix = Fix(tuple(run.output.indexes), run.output.rewrite)
        tokens = run.usage.input_tokens + run.usage.output_tokens
        return Suggestion(fix, run.usage.requests, tokens, time.perf_counter() - started)

    return suggest


def doctor_system(model: Model | str, runs: int) -> System:
    def suggest(conn: psycopg.Connection, case: Case) -> Suggestion:
        result = doctor.diagnose(conn, case.query, model, runs)
        trial = result.recommended
        fix = Fix(trial.indexes, trial.rewrite) if trial is not None else Fix()
        tokens = result.usage.input_tokens + result.usage.output_tokens
        return Suggestion(fix, result.usage.requests, tokens, result.seconds)

    return suggest


def retry_rate_limits(system: System, waits_s: Sequence[float] = (60, 120)) -> System:
    """Free API tiers allow few requests per minute: wait and try again when told to slow down."""

    def suggest(conn: psycopg.Connection, case: Case) -> Suggestion:
        for wait_s in waits_s:
            try:
                return system(conn, case)
            except ModelHTTPError as error:
                if error.status_code != 429:
                    raise
                time.sleep(wait_s)
        return system(conn, case)

    return suggest


# --- Judging and running -----------------------------------------------------------------------


def judge(
    conn: psycopg.Connection, case: Case, suggestion: Suggestion, system: str, runs: int
) -> Record:
    fix = suggestion.fix
    base = Record(
        case=case.id,
        system=system,
        control=case.control,
        outcome=Outcome.NO_FIX,
        indexes=list(fix.indexes),
        rewrite=fix.rewrite,
        model_calls=suggestion.model_calls,
        tokens=suggestion.tokens,
        seconds=suggestion.seconds,
    )
    if fix.empty:
        return replace(base, outcome=Outcome.LEFT_ALONE if case.control else Outcome.NO_FIX)

    try:
        main = lab.try_fix(conn, case.query, fix.indexes, fix.rewrite, runs=runs)
    except (psycopg.Error, ValueError) as error:
        return replace(base, outcome=Outcome.FIX_FAILED, error=str(error).strip())
    measured = replace(
        base,
        speedup=main.speedup,
        index_mb=sum(index.size_bytes for index in main.indexes) / 1024**2,
    )
    if main.results != lab.Results.IDENTICAL:
        return replace(measured, outcome=Outcome.WRONG_ROWS)
    if case.control:
        return replace(measured, outcome=Outcome.UNNEEDED)
    if not (main.verdict == lab.Verdict.FASTER and main.speedup >= MIN_SPEEDUP):
        return replace(measured, outcome=Outcome.NOT_ENOUGH)

    # Indexes must also help the same query with other values. (A rewrite is written for the
    # original values, so it can't be tried on the variant.)
    if case.variant is not None and fix.rewrite is None:
        try:
            variant = lab.try_fix(conn, case.variant, fix.indexes, runs=runs)
        except (psycopg.Error, ValueError) as error:
            return replace(measured, outcome=Outcome.FIX_FAILED, error=str(error).strip())
        measured = replace(measured, variant_speedup=variant.speedup)
        if not variant.proven:
            return replace(measured, outcome=Outcome.ONE_VALUE_ONLY)
    return replace(measured, outcome=Outcome.FIXED)


def run(
    conn: psycopg.Connection,
    cases: Iterable[Case],
    systems: dict[str, System],
    results: Path,
    runs: int = lab.DEFAULT_RUNS,
    on_record: Callable[[Record], None] = lambda record: None,
) -> list[Record]:
    """Judge every system on every case. Answers already in `results` are kept, not redone, so an
    interrupted run picks up where it stopped."""
    records = load_records(results)
    done = {(record.case, record.system) for record in records}
    results.parent.mkdir(parents=True, exist_ok=True)
    for case in cases:
        for name, system in systems.items():
            if (case.id, name) in done:
                continue
            try:
                suggestion = system(conn, case)
            except Exception as error:  # One system's failure shouldn't stop the whole run.
                record = Record(
                    case.id, name, case.control, Outcome.SYSTEM_FAILED, error=str(error)
                )
            else:
                record = judge(conn, case, suggestion, name, runs)
            with results.open("a") as file:
                file.write(json.dumps(asdict(record)) + "\n")
            records.append(record)
            on_record(record)
    return records


def load_records(path: Path) -> list[Record]:
    if not path.exists():
        return []
    records = []
    for line in path.read_text().splitlines():
        data = json.loads(line)
        records.append(Record(**{**data, "outcome": Outcome(data["outcome"])}))
    return records


# --- The scorecard -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Score:
    system: str
    fixed: int
    fixable: int
    median_speedup: float | None  # over the cases it fixed
    wrong_rows: int
    one_value_only: int
    left_alone: int
    controls: int
    index_mb: float  # total size of the indexes behind its fixes
    model_calls: float  # per case
    tokens: float  # per case
    seconds: float  # per case


def score(records: Sequence[Record]) -> list[Score]:
    scores = []
    for system in dict.fromkeys(record.system for record in records):
        mine = [record for record in records if record.system == system]
        fixable = [record for record in mine if not record.control]
        fixed = [record for record in fixable if record.outcome == Outcome.FIXED]
        controls = [record for record in mine if record.control]
        scores.append(
            Score(
                system=system,
                fixed=len(fixed),
                fixable=len(fixable),
                median_speedup=statistics.median(r.speedup for r in fixed if r.speedup)
                if fixed
                else None,
                wrong_rows=sum(record.outcome == Outcome.WRONG_ROWS for record in mine),
                one_value_only=sum(record.outcome == Outcome.ONE_VALUE_ONLY for record in mine),
                left_alone=sum(record.outcome == Outcome.LEFT_ALONE for record in controls),
                controls=len(controls),
                index_mb=sum(record.index_mb for record in fixed),
                model_calls=statistics.mean(record.model_calls for record in mine),
                tokens=statistics.mean(record.tokens for record in mine),
                seconds=statistics.mean(record.seconds for record in mine),
            )
        )
    return scores


def scorecard_markdown(records: Sequence[Record], cases: Sequence[Case]) -> str:
    """The summary table and the case-by-case table, as Markdown."""
    lines = [
        "| System | Fixed | Median speedup | Wrong rows | Helps only one value "
        "| Controls left alone | Index size | Model calls | Tokens | Seconds |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in score(records):
        speedup = lab.format_ratio(s.median_speedup) if s.median_speedup else "-"
        lines.append(
            f"| {s.system} | {s.fixed}/{s.fixable} | {speedup} | {s.wrong_rows} "
            f"| {s.one_value_only} | {s.left_alone}/{s.controls} | {s.index_mb:.1f} MB "
            f"| {s.model_calls:.1f} | {s.tokens:,.0f} | {s.seconds:.1f} |"
        )

    systems = list(dict.fromkeys(record.system for record in records))
    by_key = {(record.case, record.system): record for record in records}
    lines += [
        "",
        "| Case | " + " | ".join(systems) + " |",
        "|---|" + "---|" * len(systems),
    ]
    for case in cases:
        cells = [cell(by_key.get((case.id, system))) for system in systems]
        name = f"{case.title} (control)" if case.control else case.title
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def cell(record: Record | None) -> str:
    if record is None:
        return ""
    if record.outcome == Outcome.FIXED and record.speedup is not None:
        return lab.format_ratio(record.speedup)
    if record.outcome == Outcome.NOT_ENOUGH and record.speedup is not None:
        return f"{record.outcome} ({lab.format_ratio(record.speedup)})"
    return str(record.outcome)
