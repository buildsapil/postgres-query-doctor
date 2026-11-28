"""Records real diagnoses of the example queries for the static replay demo.

Runs the doctor on each example, against the demo database with a real model, and saves the events
the live API would have streamed, with their timings. Also saves the scorecard from bench/. The
replay demo plays these back, so it can be hosted as plain files:

    uv run python deploy/record_replay.py web/src/replay-data.json
"""

import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from dotenv import load_dotenv

from query_doctor import api, bench, doctor

PROJECT = Path(__file__).resolve().parents[1]
# The scorecard runs shown on the demo, in order. Reference and Dexter are the same in both.
RESULTS = [PROJECT / "bench" / "results.jsonl", PROJECT / "bench" / "results-run2.jsonl"]


def record(conn: psycopg.Connection, example: api.Example) -> dict[str, Any]:
    started = time.perf_counter()
    events: list[dict[str, Any]] = []

    def emit(event: str, data: Any) -> None:
        at_ms = round((time.perf_counter() - started) * 1000)
        events.append({"at_ms": at_ms, "event": event, "data": data})

    result = doctor.diagnose(
        conn,
        example.sql,
        doctor.DEFAULT_MODEL,
        on_trial=lambda trial: emit("trial", api.trial_event(trial).model_dump(mode="json")),
        on_context=lambda text: emit("context", {"text": text}),
    )
    emit("diagnosis", api.diagnosis_event(result).model_dump(mode="json"))
    return {"example": example.model_dump(), "events": events}


def scorecard() -> list[dict[str, Any]]:
    """Per system: what it scored in each run, and its average cost per query."""
    runs = [bench.score(bench.load_records(path)) for path in RESULTS]
    rows = []
    for scores in zip(*runs, strict=True):
        rows.append(
            {
                "system": scores[0].system,
                "runs": [
                    {
                        "fixed": s.fixed,
                        "fixable": s.fixable,
                        "wrong_rows": s.wrong_rows,
                        "one_value_only": s.one_value_only,
                        "left_alone": s.left_alone,
                        "controls": s.controls,
                    }
                    for s in scores
                ],
                "model_calls": sum(s.model_calls for s in scores) / len(scores),
                "tokens": sum(s.tokens for s in scores) / len(scores),
                "seconds": sum(s.seconds for s in scores) / len(scores),
            }
        )
    return rows


def main(output: Path) -> None:
    load_dotenv(PROJECT / ".env")
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    recordings = []
    with psycopg.connect(api.get_database_url(), autocommit=True) as conn:
        for name in api.EXAMPLES:
            print(f"recording {name}...", flush=True)
            recordings.append(record(conn, api.load_example(name)))
    data = {
        "model": doctor.DEFAULT_MODEL,
        "model_label": api.MODELS[doctor.DEFAULT_MODEL][0],
        "recorded_on": date.today().isoformat(),
        "recordings": recordings,
        "scorecard": scorecard(),
    }
    output.write_text(json.dumps(data, indent=2) + "\n")
    print(f"wrote {output}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
