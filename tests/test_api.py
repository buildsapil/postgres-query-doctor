import json
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from query_doctor import api
from tests.scripted_model import ScriptedModel, answer, try_fix

SLOW_QUERY = "SELECT id, label FROM items WHERE group_id = 7 ORDER BY id"
GROUP_INDEX = "CREATE INDEX ON items (group_id)"


@pytest.fixture
def client(items: psycopg.Connection) -> Iterator[TestClient]:
    api.app.dependency_overrides[api.get_database_url] = lambda: f"dbname={items.info.dbname}"
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


def use_model(model: ScriptedModel) -> None:
    api.app.dependency_overrides[api.get_model] = lambda: model


def stream_events(client: TestClient, query: str = SLOW_QUERY) -> list[tuple[str, Any]]:
    """POST a diagnosis and parse the server-sent events into (event, data) pairs."""
    body = {"query": query, "model": "scripted"}
    with client.stream("POST", "/api/diagnose", json=body) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            events.append((fields["event"], json.loads(fields["data"])))
    return events


def test_config_offers_models_with_a_key_and_the_examples(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    config = client.get("/api/config").json()

    assert config["models"] == [
        {"id": "google:gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite"}
    ]
    assert config["default_model"] == "google:gemini-3.5-flash-lite"
    assert [example["name"] for example in config["examples"]] == list(api.EXAMPLES)
    assert config["examples"][0]["title"] == "A user's 10 most-upvoted answers."


def test_diagnosis_streams_context_then_trials_then_the_diagnosis(client: TestClient) -> None:
    use_model(ScriptedModel(try_fix(indexes=[GROUP_INDEX]), answer(recommended_trial=1)))

    events = stream_events(client)

    assert [name for name, _ in events] == ["context", "trial", "trial", "diagnosis"]
    assert "Seq Scan on items" in events[0][1]["text"]
    started, finished = events[1][1], events[2][1]
    assert started["indexes"] == [GROUP_INDEX]
    assert started["result"] is None
    assert finished["result"]["proven"] is True
    assert finished["result"]["indexes"][0]["name"] == "items_group_id_idx"
    diagnosis = events[3][1]
    assert diagnosis["recommended_trial"] == 1
    assert diagnosis["model"] == "scripted"
    assert diagnosis["model_calls"] == 2


def test_a_failure_arrives_as_an_error_event(client: TestClient) -> None:
    use_model(ScriptedModel())
    api.app.dependency_overrides[api.get_database_url] = lambda: "dbname=no_such_database"

    events = stream_events(client)

    [(name, data)] = events
    assert name == "error"
    assert "no_such_database" in data["message"]


def test_unknown_models_are_refused(client: TestClient) -> None:
    response = client.post("/api/diagnose", json={"query": SLOW_QUERY, "model": "made:up"})

    assert response.status_code == 422
    assert "unknown or unavailable model" in response.json()["detail"]


def test_empty_queries_are_refused(client: TestClient) -> None:
    use_model(ScriptedModel())

    response = client.post("/api/diagnose", json={"query": "", "model": "scripted"})

    assert response.status_code == 422


def test_rate_limits_count_per_client_and_per_day() -> None:
    limits = api.RateLimits(per_client_per_hour=2, per_day=3)

    assert limits.admit("a", now=0) is None
    assert limits.admit("a", now=1) is None
    assert "2 per hour" in (limits.admit("a", now=2) or "")
    assert limits.admit("b", now=3) is None
    assert "today's diagnoses" in (limits.admit("c", now=4) or "")
    assert limits.admit("a", now=86_402) is None  # A day later, both windows have moved on.


def test_diagnoses_over_the_limit_are_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "rate_limits", api.RateLimits(per_client_per_hour=1))
    use_model(ScriptedModel(answer(recommended_trial=None)))
    assert stream_events(client)[-1][0] == "diagnosis"

    response = client.post("/api/diagnose", json={"query": SLOW_QUERY, "model": "scripted"})

    assert response.status_code == 429
    assert "1 per hour" in response.json()["detail"]
