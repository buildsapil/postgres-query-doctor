"""Web API: run a diagnosis and stream its progress to the browser as server-sent events.

Events, in order: "queued" (only if another diagnosis is running), "context" (what the model
starts from), "trial" (once when a trial starts, again when the lab is done with it), and finally
"diagnosis" or "error".
"""

import asyncio
import logging
import os
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pydantic_ai.models import Model, infer_model

from query_doctor import doctor, lab

logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = PROJECT_DIR / "examples"
WEB_DIST = PROJECT_DIR / "web" / "dist"
EXAMPLES = ("top_answers", "answer_counts", "unanswered")
# Model id -> (label, the environment variables that can hold its API key)
MODELS = {
    "google:gemini-3.5-flash-lite": ("Gemini 3.5 Flash-Lite", ("GOOGLE_API_KEY", "GEMINI_API_KEY")),
    "groq:openai/gpt-oss-120b": ("Groq gpt-oss-120b", ("GROQ_API_KEY",)),
}
MAX_QUERY_LENGTH = 10_000

# One diagnosis at a time: two would share the machine and distort each other's timings.
lab_lock = asyncio.Lock()

app = FastAPI(title="Postgres Query Doctor")


@dataclass
class RateLimits:
    """Caps for a public demo, where every diagnosis runs real queries and spends API quota.
    Unset (the default) means no cap."""

    per_client_per_hour: int | None = None
    per_day: int | None = None
    _by_client: dict[str, deque[float]] = field(default_factory=lambda: defaultdict(deque))
    _all: deque[float] = field(default_factory=deque)

    @classmethod
    def from_env(cls) -> RateLimits:
        def read(name: str) -> int | None:
            value = os.environ.get(name)
            return int(value) if value else None

        return cls(read("QUERY_DOCTOR_DIAGNOSES_PER_HOUR"), read("QUERY_DOCTOR_DIAGNOSES_PER_DAY"))

    def admit(self, client: str, now: float) -> str | None:
        """Count a diagnosis for this client, or return why it has to wait."""
        mine = self._by_client[client]
        for times, window_s in ((mine, 3600), (self._all, 86400)):
            while times and times[0] <= now - window_s:
                times.popleft()
        if self.per_day is not None and len(self._all) >= self.per_day:
            return "The demo has used up today's diagnoses. Please try again tomorrow."
        if self.per_client_per_hour is not None and len(mine) >= self.per_client_per_hour:
            return (
                f"The demo allows {self.per_client_per_hour} per hour for each visitor. "
                "Please try again a bit later."
            )
        mine.append(now)
        self._all.append(now)
        return None


rate_limits = RateLimits.from_env()


class ModelOption(BaseModel):
    id: str
    label: str


class Example(BaseModel):
    name: str
    title: str
    sql: str


class Config(BaseModel):
    models: list[ModelOption]
    default_model: str | None
    examples: list[Example]


class DiagnoseRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH)
    model: str


class IndexResult(BaseModel):
    name: str
    size_bytes: int
    build_ms: float


class TrialResult(BaseModel):
    verdict: lab.Verdict
    results: lab.Results
    proven: bool
    speedup: float
    before_ms: float
    after_ms: float
    before_rows: int
    after_rows: int
    indexes: list[IndexResult]
    scans_after: list[str]


class TrialEvent(BaseModel):
    id: int
    indexes: list[str]
    rewrite: str | None
    result: TrialResult | None  # None while the lab is still testing it, or if it failed
    error: str | None


class DiagnosisEvent(BaseModel):
    problem: str
    explanation: str
    recommended_trial: int | None
    model: str
    model_calls: int
    tokens: int
    seconds: float


def get_database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if url is None:
        raise HTTPException(500, "DATABASE_URL is not set")
    return url


def available_models() -> dict[str, str]:
    """Models whose API key is set, as id -> label."""
    return {
        model_id: label
        for model_id, (label, key_vars) in MODELS.items()
        if any(os.environ.get(var) for var in key_vars)
    }


def get_model(
    request: DiagnoseRequest, models: Annotated[dict[str, str], Depends(available_models)]
) -> Model:
    if request.model not in models:
        raise HTTPException(422, f"unknown or unavailable model: {request.model}")
    return infer_model(request.model)


def check_rate_limits(request: Request) -> None:
    client = request.client.host if request.client else "unknown"
    if (refusal := rate_limits.admit(client, time.monotonic())) is not None:
        raise HTTPException(429, refusal)


@app.get("/api/config")
def config(models: Annotated[dict[str, str], Depends(available_models)]) -> Config:
    default = doctor.DEFAULT_MODEL if doctor.DEFAULT_MODEL in models else next(iter(models), None)
    return Config(
        models=[ModelOption(id=model_id, label=label) for model_id, label in models.items()],
        default_model=default,
        examples=[load_example(name) for name in EXAMPLES],
    )


@app.post("/api/diagnose", response_class=EventSourceResponse)
async def diagnose(
    request: DiagnoseRequest,
    model: Annotated[Model, Depends(get_model)],
    database_url: Annotated[str, Depends(get_database_url)],
    _: Annotated[None, Depends(check_rate_limits)],
) -> AsyncIterator[ServerSentEvent]:
    loop = asyncio.get_running_loop()
    events: asyncio.Queue[ServerSentEvent | None] = asyncio.Queue()

    def emit(event: str, data: Any) -> None:
        loop.call_soon_threadsafe(events.put_nowait, ServerSentEvent(event=event, data=data))

    def work() -> None:
        try:
            with psycopg.connect(database_url, autocommit=True) as conn:
                result = doctor.diagnose(
                    conn,
                    request.query,
                    model,
                    on_trial=lambda trial: emit("trial", trial_event(trial)),
                    on_context=lambda text: emit("context", {"text": text}),
                )
            emit("diagnosis", diagnosis_event(result))
        except Exception as error:  # The browser should hear about any failure, not just hang.
            logger.exception("diagnosis failed")
            emit("error", {"message": str(error) or type(error).__name__})
        finally:
            loop.call_soon_threadsafe(events.put_nowait, None)
            # Released here, not when the stream ends: if the browser disconnects early, the
            # diagnosis keeps running and must still keep others waiting until it's done.
            loop.call_soon_threadsafe(lab_lock.release)

    if lab_lock.locked():
        yield ServerSentEvent(event="queued", data={})
    await lab_lock.acquire()
    worker = loop.run_in_executor(None, work)
    while (event := await events.get()) is not None:
        yield event
    await worker


def load_example(name: str) -> Example:
    sql = (EXAMPLES_DIR / f"{name}.sql").read_text()
    first_line = sql.splitlines()[0]
    title = first_line.removeprefix("--").strip() if first_line.startswith("--") else name
    return Example(name=name, title=title, sql=sql)


def trial_event(trial: doctor.Trial) -> TrialEvent:
    result = None
    if (comparison := trial.comparison) is not None:
        result = TrialResult(
            verdict=comparison.verdict,
            results=comparison.results,
            proven=comparison.proven,
            speedup=comparison.speedup,
            before_ms=comparison.before.median_ms,
            after_ms=comparison.after.median_ms,
            before_rows=len(comparison.before.rows),
            after_rows=len(comparison.after.rows),
            indexes=[
                IndexResult(name=index.name, size_bytes=index.size_bytes, build_ms=index.build_ms)
                for index in comparison.indexes
            ],
            scans_after=list(lab.scans(comparison.after.plan["Plan"])),
        )
    return TrialEvent(
        id=trial.id,
        indexes=list(trial.indexes),
        rewrite=trial.rewrite,
        result=result,
        error=trial.error,
    )


def diagnosis_event(result: doctor.Result) -> DiagnosisEvent:
    return DiagnosisEvent(
        problem=result.diagnosis.problem,
        explanation=result.diagnosis.explanation,
        recommended_trial=result.diagnosis.recommended_trial,
        model=result.model,
        model_calls=result.usage.requests,
        tokens=result.usage.input_tokens + result.usage.output_tokens,
        seconds=result.seconds,
    )


# The built web UI (`pnpm build`), served from the same place as the API for the deployed demo.
# Mounted last, so the /api routes above take precedence. In development, Vite serves the UI.
if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
