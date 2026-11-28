"""The doctor: an AI agent that proposes fixes for a slow query and proves them in the lab.

The model only decides what to try and which trial to recommend. Every number in the final
report comes from the lab, and the model can't recommend a trial the lab didn't prove.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import psycopg
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext, RunUsage, ToolOutput, UsageLimits
from pydantic_ai.models import Model

from query_doctor import context, lab

DEFAULT_MODEL = "google:gemini-3.5-flash-lite"
MAX_TRIALS = 5

# Shared with the scorecard's "plain AI advice" baseline, so both get the same expertise.
GOOD_FIXES = """\
What makes a good fix:
- An index on the columns the query filters or joins on: equality columns first, then range or
  sort columns.
- Treat literal values in the query as parameters that change on every call: an id, a date, a
  search term. Never build an index that only helps one of those values, such as
  "WHERE owner_user_id = 1876". A partial index is fine for a fixed category the query always
  uses, such as a type or status code.
- Prefer a smaller fix (one index instead of two, an index instead of a rewrite) only if it keeps
  nearly all of the speedup: a fix that is many times faster is worth an extra index of a few
  megabytes.
- A correlated subquery that runs once per row can often become a join with GROUP BY.
- A rewrite must return exactly the same rows in the same order. Watch for NULLs (NOT IN never
  matches when the subquery returns a NULL), duplicate rows from joins, and ties in ORDER BY.
"""

INSTRUCTIONS = f"""\
You are a PostgreSQL performance expert. You get a slow query, its EXPLAIN ANALYZE plan and the
tables it reads. Find a change that makes it faster without changing its result.

Work like this:
1. Read the plan and find where the time goes: the slowest nodes, scans that throw away most
   rows ("Rows Removed by Filter"), loops that repeat work, big sorts.
2. Test your best idea with try_fix. A fix is CREATE INDEX statements, a rewritten query, or
   both. The lab builds the indexes on a sandbox copy, times the query, compares its rows with
   the original's, and undoes everything.
3. If it didn't help enough, use what the lab told you and try something different. If a fix
   with several indexes worked, check whether a smaller one does about as well. Don't spend
   trials on tiny variations.
4. Give your diagnosis with give_diagnosis.

{GOOD_FIXES}
Only the lab measures. Never guess timings. Recommend the fastest trial the lab proved faster
with identical rows; if none was, recommend none and say why.
"""


@dataclass
class Trial:
    """One fix the doctor asked the lab to test."""

    id: int
    indexes: tuple[str, ...]
    rewrite: str | None
    comparison: lab.Comparison | None = None  # None until the lab has finished, or if it failed
    error: str | None = None

    @property
    def proven(self) -> bool:
        return self.comparison is not None and self.comparison.proven


@dataclass
class Session:
    """What the agent's tools work with during one diagnosis."""

    conn: psycopg.Connection
    query: str
    runs: int
    max_trials: int
    on_trial: Callable[[Trial], None]  # Called when a trial starts and again when it ends.
    trials: list[Trial] = field(default_factory=list)


class Diagnosis(BaseModel):
    problem: str = Field(
        description="Why the query is slow, in one or two plain sentences, without numbers."
    )
    recommended_trial: int | None = Field(
        description="Id of the trial to recommend: one the lab proved faster with identical "
        "rows. Null if no trial was."
    )
    explanation: str = Field(
        description="Why the recommended fix works, or why nothing helped, in two or three plain "
        "sentences. No timings or speedups: the report shows the lab's measurements."
    )


@dataclass(frozen=True)
class Result:
    diagnosis: Diagnosis
    trials: tuple[Trial, ...]
    model: str
    usage: RunUsage
    seconds: float

    @property
    def recommended(self) -> Trial | None:
        return next((t for t in self.trials if t.id == self.diagnosis.recommended_trial), None)


agent = Agent(
    deps_type=Session,
    output_type=ToolOutput(Diagnosis, name="give_diagnosis"),
    instructions=INSTRUCTIONS,
    # Models sometimes call a tool by the wrong name or send an empty reply; let them recover.
    retries=3,
)


@agent.instructions
def trial_budget(ctx: RunContext[Session]) -> str:
    return f"You can run at most {ctx.deps.max_trials} trials."


# Trials share one database connection, so they must never run at the same time.
@agent.tool(sequential=True)
def try_fix(ctx: RunContext[Session], indexes: list[str], rewrite: str | None = None) -> str:
    """Test a fix in the lab: build the indexes on a sandbox copy, time the query (or the
    rewrite) against the original, compare their rows, then undo everything.

    Args:
        indexes: CREATE INDEX statements to build. Empty when trying only a rewrite.
        rewrite: The full rewritten query, or null to time the original query with the indexes.
    """
    session = ctx.deps
    if len(session.trials) >= session.max_trials:
        return "No trials left. Give your diagnosis now."

    trial = Trial(len(session.trials) + 1, tuple(indexes), rewrite)
    session.trials.append(trial)
    session.on_trial(trial)
    try:
        trial.comparison = lab.try_fix(
            session.conn, session.query, indexes, rewrite, runs=session.runs
        )
    except (psycopg.Error, ValueError) as error:
        trial.error = str(error).strip()
    session.on_trial(trial)
    return summarize(trial)


@agent.output_validator
def recommend_only_proven_trials(ctx: RunContext[Session], diagnosis: Diagnosis) -> Diagnosis:
    if diagnosis.recommended_trial is None:
        return diagnosis
    trial = next((t for t in ctx.deps.trials if t.id == diagnosis.recommended_trial), None)
    if trial is None:
        raise ModelRetry(f"There is no trial {diagnosis.recommended_trial}.")
    if not trial.proven:
        raise ModelRetry(
            f"You can't recommend trial {trial.id}; the lab didn't prove it. {summarize(trial)} "
            "Recommend a trial the lab proved faster with identical rows, or none."
        )
    return diagnosis


def diagnose(
    conn: psycopg.Connection,
    query: str,
    model: Model | str = DEFAULT_MODEL,
    runs: int = lab.DEFAULT_RUNS,
    max_trials: int = MAX_TRIALS,
    on_trial: Callable[[Trial], None] = lambda trial: None,
    on_context: Callable[[str], None] = lambda text: None,
) -> Result:
    """Find a proven fix for a slow query. The callbacks report progress as it happens: the
    context the model starts from, then each trial as it starts and as it ends."""
    started = time.perf_counter()
    session = Session(conn, query, runs, max_trials, on_trial)
    described = context.describe(conn, query)
    on_context(described)
    run = agent.run_sync(
        described,
        model=model,
        deps=session,
        # Room for every trial, the final answer and a few retries, and no more.
        usage_limits=UsageLimits(request_limit=max_trials + 6),
    )
    model_name = model if isinstance(model, str) else model.model_name
    return Result(
        run.output, tuple(session.trials), model_name, run.usage, time.perf_counter() - started
    )


def summarize(trial: Trial) -> str:
    """What the lab found, for the model to read."""
    if trial.error is not None:
        return f"Trial {trial.id} failed: {trial.error}"
    comparison = trial.comparison
    assert comparison is not None  # A trial without an error has finished.
    before, after = comparison.before, comparison.after
    lines = [
        f"Trial {trial.id}: {comparison.verdict} "
        f"({lab.format_ms(before.median_ms)} -> {lab.format_ms(after.median_ms)} median, "
        f"{lab.format_ratio(comparison.speedup)}). Rows: {comparison.results} "
        f"({len(before.rows)} before, {len(after.rows)} after).",
        f"Proven: {'yes' if trial.proven else 'no'}.",
    ]
    lines += [
        f"Index {index.name}: {index.size_bytes / 1024**2:.1f} MB, "
        f"built in {index.build_ms:.0f} ms."
        for index in comparison.indexes
    ]
    lines.append(f"Plan after: {'; '.join(lab.scans(after.plan['Plan']))}")
    return "\n".join(lines)
