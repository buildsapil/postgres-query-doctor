"""Command-line entry point: `query-doctor <command>`."""

import argparse
import os
import time
from collections.abc import Sequence
from pathlib import Path

import psycopg
import uvicorn
from dotenv import find_dotenv, load_dotenv
from pydantic_ai import AgentRunError, UserError
from pydantic_ai.models import infer_model

from query_doctor import bench, doctor, lab, mcp_server, report, stackexchange

SYSTEMS = ("reference", "dexter", "plain", "doctor")


def main(argv: Sequence[str] | None = None) -> None:
    # API keys and DATABASE_URL can live in a .env file in the current folder or above it.
    load_dotenv(find_dotenv(usecwd=True))
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

    database = argparse.ArgumentParser(add_help=False)
    database.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="Target database, e.g. postgresql:///stackexchange_dba (default: $DATABASE_URL).",
    )
    timing = argparse.ArgumentParser(add_help=False)
    timing.add_argument(
        "--runs", type=int, default=lab.DEFAULT_RUNS, help="Timed runs per side (default: 5)."
    )

    parser = argparse.ArgumentParser(prog="query-doctor")
    commands = parser.add_subparsers(dest="command", required=True)

    load = commands.add_parser(
        "load-stackexchange",
        parents=[database],
        help="Load an unpacked Stack Exchange data dump (folder of XML files) into Postgres.",
    )
    load.add_argument("data_dir", type=Path)

    try_fix = commands.add_parser(
        "try-fix",
        parents=[database, timing],
        help="Time a query before and after a fix (indexes and/or a rewrite), then undo the fix.",
    )
    try_fix.add_argument("query_file", type=Path, help="File with the slow query.")
    try_fix.add_argument(
        "--index",
        action="append",
        default=[],
        help='A CREATE INDEX statement to try. Repeat for several, e.g. --index "CREATE INDEX ..."',
    )
    try_fix.add_argument("--rewrite", type=Path, help="File with a rewritten version of the query.")

    diagnose = commands.add_parser(
        "diagnose",
        parents=[database, timing],
        help="Let the AI doctor find a fix and prove it in the lab.",
    )
    diagnose.add_argument("query_file", type=Path, help="File with the slow query.")
    diagnose.add_argument(
        "--model",
        default=os.environ.get("QUERY_DOCTOR_MODEL", doctor.DEFAULT_MODEL),
        help=f"Pydantic AI model name (default: $QUERY_DOCTOR_MODEL or {doctor.DEFAULT_MODEL}).",
    )
    diagnose.add_argument(
        "--max-trials",
        type=int,
        default=doctor.MAX_TRIALS,
        help=f"Most fixes the doctor may test (default: {doctor.MAX_TRIALS}).",
    )

    bench_command = commands.add_parser(
        "bench",
        parents=[database, timing],
        help="Run the scorecard: every system on every benchmark query, judged by the lab.",
    )
    bench_command.add_argument(
        "--systems",
        default=",".join(SYSTEMS),
        help=f"Comma-separated, from: {', '.join(SYSTEMS)} (default: all).",
    )
    bench_command.add_argument(
        "--model",
        default=os.environ.get("QUERY_DOCTOR_MODEL", doctor.DEFAULT_MODEL),
        help="Model for the plain and doctor systems.",
    )
    bench_command.add_argument("--cases", type=Path, default=Path("bench/cases.toml"))
    bench_command.add_argument("--only", help="Comma-separated case ids to run (default: all).")
    bench_command.add_argument(
        "--results",
        type=Path,
        default=Path("bench/results.jsonl"),
        help="Answers already in this file are kept, not redone. Delete it to start over.",
    )

    commands.add_parser(
        "mcp",
        parents=[database],
        help="Run the MCP server (over stdio) so AI coding tools can use the lab and the doctor.",
    )

    serve = commands.add_parser(
        "serve", parents=[database], help="Run the web API that the web UI talks to."
    )
    serve.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 inside a container.")
    serve.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    if args.database_url is None:
        parser.error("pass --database-url or set DATABASE_URL")

    try:
        match args.command:
            case "load-stackexchange":
                load_stackexchange(args.data_dir, args.database_url)
            case "bench":
                run_bench(args)
            case "mcp":
                os.environ["DATABASE_URL"] = args.database_url  # The tools read it per call.
                mcp_server.server.run()
            case "serve":
                os.environ["DATABASE_URL"] = args.database_url  # The API reads it per request.
                uvicorn.run("query_doctor.api:app", host=args.host, port=args.port)
            case "try-fix":
                query = args.query_file.read_text()
                rewrite = args.rewrite.read_text() if args.rewrite else None
                with psycopg.connect(args.database_url, autocommit=True) as conn:
                    print(
                        report.comparison(lab.try_fix(conn, query, args.index, rewrite, args.runs))
                    )
            case "diagnose":
                query = args.query_file.read_text()
                # Fails here, before any work, if the API key is missing.
                model = infer_model(args.model)
                print(f"Diagnosing {args.query_file} with {args.model}\n", flush=True)
                with psycopg.connect(args.database_url, autocommit=True) as conn:
                    result = doctor.diagnose(
                        conn, query, model, args.runs, args.max_trials, print_trial
                    )
                print(report.diagnosis(result))
    # UserError covers a missing API key; AgentRunError covers model and usage-limit errors.
    except (psycopg.Error, ValueError, OSError, AgentRunError, UserError) as error:
        parser.exit(1, f"error: {error}\n")


def run_bench(args: argparse.Namespace) -> None:
    cases = bench.load_cases(args.cases)
    if args.only:
        cases = [case for case in cases if case.id in args.only.split(",")]
    names = args.systems.split(",")
    if unknown := set(names) - set(SYSTEMS):
        raise ValueError(f"unknown systems: {', '.join(sorted(unknown))}")
    model = infer_model(args.model) if {"plain", "doctor"} & set(names) else args.model
    systems: dict[str, bench.System] = {
        "reference": bench.reference,
        "dexter": bench.dexter,
        "plain": bench.retry_rate_limits(bench.plain(model)),
        "doctor": bench.retry_rate_limits(bench.doctor_system(model, args.runs)),
    }
    with psycopg.connect(args.database_url, autocommit=True) as conn:
        records = bench.run(
            conn,
            cases,
            {name: systems[name] for name in names},
            args.results,
            args.runs,
            on_record=lambda r: print(f"{r.case:<26} {r.system:<10} {bench.cell(r)}", flush=True),
        )
    scorecard = bench.scorecard_markdown(records, cases)
    args.results.with_suffix(".md").write_text(
        f"Model for plain and doctor: `{args.model}`\n\n{scorecard}\n"
    )
    print(f"\n{scorecard}")


def load_stackexchange(data_dir: Path, database_url: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        # HypoPG lets the doctor test "what-if" indexes without building them.
        conn.execute("CREATE EXTENSION IF NOT EXISTS hypopg")

        print(f"{'table':<14} {'rows':>10} {'size':>10} {'seconds':>8}")
        for table in stackexchange.TABLES:
            started = time.perf_counter()
            rows = stackexchange.load_table(conn, table, data_dir)
            elapsed = time.perf_counter() - started
            row = conn.execute(
                "SELECT pg_size_pretty(pg_total_relation_size(%s::regclass))", [table.name]
            ).fetchone()
            size = row[0] if row else "?"
            print(f"{table.name:<14} {rows:>10,} {size:>10} {elapsed:>8.1f}", flush=True)


def print_trial(trial: doctor.Trial) -> None:
    """Live progress: what the doctor is trying, then what the lab found."""
    if trial.comparison is None and trial.error is None:
        print(report.labeled(f"Trial {trial.id}", report.fix_lines(trial)), flush=True)
    elif trial.error is not None:
        print(report.labeled("", [f"-> failed: {trial.error}"]) + "\n", flush=True)
    else:
        print(report.labeled("", [f"-> {report.trial_outcome(trial)}"]) + "\n", flush=True)
