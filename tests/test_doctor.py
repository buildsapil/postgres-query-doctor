"""The doctor's loop, driven by a scripted model instead of a real one: no API key, no cost."""

import psycopg
from pydantic_ai import RetryPromptPart, ToolReturnPart

from query_doctor import doctor
from tests.scripted_model import ScriptedModel, answer, try_fix

SLOW_QUERY = "SELECT id, label FROM items WHERE group_id = 7 ORDER BY id"
GROUP_INDEX = "CREATE INDEX ON items (group_id)"
WRONG_REWRITE = "SELECT id, label FROM items WHERE group_id = 8 ORDER BY id"


def test_recommends_a_fix_the_lab_proved(items: psycopg.Connection) -> None:
    model = ScriptedModel(try_fix(indexes=[GROUP_INDEX]), answer(recommended_trial=1))
    progress: list[str] = []

    result = doctor.diagnose(
        items, SLOW_QUERY, model, runs=3, on_trial=lambda t: progress.append(t.error or "")
    )

    trial = result.recommended
    assert trial is not None and trial.proven
    assert trial.comparison is not None
    assert trial.comparison.indexes[0].name == "items_group_id_idx"
    assert len(progress) == 2  # once when the trial starts, once when it ends
    assert result.usage.requests == 2
    assert result.model == "scripted"
    first_prompt = str(model.requests[0])
    assert "Seq Scan on items" in first_prompt and "group_id integer" in first_prompt
    assert items.execute(
        "SELECT count(*) FROM pg_indexes WHERE tablename = 'items'"
    ).fetchone() == (1,)


def test_cannot_recommend_a_fix_the_lab_did_not_prove(items: psycopg.Connection) -> None:
    model = ScriptedModel(
        try_fix(indexes=[], rewrite=WRONG_REWRITE),
        answer(recommended_trial=1),  # refused: the rewrite returns other rows
        answer(recommended_trial=None),
    )

    result = doctor.diagnose(items, SLOW_QUERY, model, runs=1)

    assert result.diagnosis.recommended_trial is None
    assert result.recommended is None
    [retry] = model.last_parts(2)
    assert isinstance(retry, RetryPromptPart)
    assert "the lab didn't prove it" in str(retry.content)


def test_a_failed_trial_is_reported_back_to_the_model(items: psycopg.Connection) -> None:
    model = ScriptedModel(
        try_fix(indexes=["CREATE INDEX ON no_such_table (x)"]), answer(recommended_trial=None)
    )

    result = doctor.diagnose(items, SLOW_QUERY, model, runs=1)

    assert result.trials[0].error is not None
    assert "does not exist" in result.trials[0].error
    [tool_return] = model.last_parts(1)
    assert isinstance(tool_return, ToolReturnPart)
    assert str(tool_return.content).startswith("Trial 1 failed")


def test_stops_testing_when_the_trial_budget_is_spent(items: psycopg.Connection) -> None:
    model = ScriptedModel(
        try_fix(indexes=[GROUP_INDEX]),
        try_fix(indexes=["CREATE INDEX ON items (group_id, id)"]),
        answer(recommended_trial=None),
    )

    result = doctor.diagnose(items, SLOW_QUERY, model, runs=1, max_trials=1)

    assert len(result.trials) == 1
    [tool_return] = model.last_parts(2)
    assert tool_return.content == "No trials left. Give your diagnosis now."
