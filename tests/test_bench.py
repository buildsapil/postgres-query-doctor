from pathlib import Path

import psycopg
import pytest
from pydantic_ai import ModelHTTPError, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from query_doctor import bench
from query_doctor.bench import Case, Fix, Outcome, Record, Suggestion
from tests.scripted_model import ScriptedModel, answer, try_fix

GROUP_INDEX = "CREATE INDEX ON items (group_id)"
CASE = Case(
    id="group",
    title="Items in a group",
    query="SELECT id, label FROM items WHERE group_id = 7 ORDER BY id",
    variant="SELECT id, label FROM items WHERE group_id = 8 ORDER BY id",
    reference=Fix((GROUP_INDEX,)),
)
CONTROL = Case(
    id="by_id", title="One item", query="SELECT label FROM items WHERE id = 5", control=True
)


def test_the_benchmark_file_is_valid() -> None:
    cases = bench.load_cases(Path(__file__).parents[1] / "bench" / "cases.toml")

    assert len(cases) >= 15
    assert all(case.reference is not None for case in cases if not case.control)
    assert sum(case.control for case in cases) == 3


@pytest.mark.parametrize(
    ("toml", "error"),
    [
        ('[[case]]\nid = "a"\ntitle = "t"\nquery = "SELECT 1"\n' * 2, "unique"),
        ('[[case]]\nid = "a"\ntitle = "t"\nquery = "SELECT 1"\n', "reference fix"),
    ],
)
def test_bad_benchmark_files_are_refused(tmp_path: Path, toml: str, error: str) -> None:
    path = tmp_path / "cases.toml"
    path.write_text(toml)

    with pytest.raises(ValueError, match=error):
        bench.load_cases(path)


@pytest.mark.parametrize(
    ("case", "fix", "outcome"),
    [
        (CASE, Fix((GROUP_INDEX,)), Outcome.FIXED),
        # Fast for group 7 only: the partial index can't help the variant, group 8.
        (CASE, Fix(("CREATE INDEX ON items (id) WHERE group_id = 7",)), Outcome.ONE_VALUE_ONLY),
        (CASE, Fix(("CREATE INDEX ON items (label)",)), Outcome.NOT_ENOUGH),
        (CASE, Fix(rewrite=CASE.variant), Outcome.WRONG_ROWS),
        (CASE, Fix(("CREATE INDEX ON items (no_such_column)",)), Outcome.FIX_FAILED),
        (CASE, Fix(), Outcome.NO_FIX),
        (CONTROL, Fix(), Outcome.LEFT_ALONE),
        (CONTROL, Fix(("CREATE INDEX ON items (label)",)), Outcome.UNNEEDED),
    ],
)
def test_the_lab_judges_each_fix(
    items: psycopg.Connection, case: Case, fix: Fix, outcome: Outcome
) -> None:
    record = bench.judge(items, case, Suggestion(fix), "test", runs=3)

    assert record.outcome == outcome


def test_a_fix_records_its_speedups_and_index_size(items: psycopg.Connection) -> None:
    record = bench.judge(items, CASE, Suggestion(Fix((GROUP_INDEX,)), 4, 900, 2.5), "x", runs=3)

    assert record.speedup is not None and record.speedup > bench.MIN_SPEEDUP
    assert record.variant_speedup is not None and record.variant_speedup > 1
    assert record.index_mb > 0
    assert (record.model_calls, record.tokens, record.seconds) == (4, 900, 2.5)


def test_runs_resume_where_they_stopped(items: psycopg.Connection, tmp_path: Path) -> None:
    calls: list[str] = []

    def good(conn: psycopg.Connection, case: Case) -> Suggestion:
        calls.append(case.id)
        return Suggestion(Fix((GROUP_INDEX,)))

    def broken(conn: psycopg.Connection, case: Case) -> Suggestion:
        raise RuntimeError("out of quota")

    results = tmp_path / "results.jsonl"
    systems: dict[str, bench.System] = {"good": good, "broken": broken}

    first = bench.run(items, [CASE], systems, results, runs=1)
    second = bench.run(items, [CASE], systems, results, runs=1)

    assert calls == ["group"]
    assert [r.outcome for r in first] == [Outcome.FIXED, Outcome.SYSTEM_FAILED]
    assert second == first
    assert first[1].error == "out of quota"


def test_plain_ai_advice_is_one_model_call(items: psycopg.Connection) -> None:
    def respond(messages: object, info: AgentInfo) -> ModelResponse:
        fix = {"indexes": [GROUP_INDEX], "rewrite": None}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, fix)])

    suggestion = bench.plain(FunctionModel(respond))(items, CASE)

    assert suggestion.fix == Fix((GROUP_INDEX,))
    assert suggestion.model_calls == 1


def test_the_doctor_system_suggests_its_recommended_trial(items: psycopg.Connection) -> None:
    model = ScriptedModel(try_fix(indexes=[GROUP_INDEX]), answer(recommended_trial=1))

    suggestion = bench.doctor_system(model, runs=3)(items, CASE)

    assert suggestion.fix == Fix((GROUP_INDEX,))
    assert suggestion.model_calls == 2


def test_rate_limited_systems_wait_and_try_again() -> None:
    attempts: list[int] = []

    def flaky(conn: psycopg.Connection, case: Case) -> Suggestion:
        attempts.append(1)
        if len(attempts) == 1:
            raise ModelHTTPError(429, "model")
        return Suggestion(Fix())

    suggestion = bench.retry_rate_limits(flaky, waits_s=(0,))(None, CASE)  # type: ignore[arg-type]

    assert suggestion == Suggestion(Fix())
    assert len(attempts) == 2


def test_parse_dexter_output() -> None:
    output = (
        "Index found: public.posts (owner_user_id, post_type_id)\n"
        "Index found: public.votes (post_id)\n"
    )

    assert bench.parse_dexter(output) == Fix(
        (
            "CREATE INDEX ON public.posts (owner_user_id, post_type_id)",
            "CREATE INDEX ON public.votes (post_id)",
        )
    )
    assert bench.parse_dexter("No new indexes found\n") == Fix()


def test_scorecard_summarizes_each_system() -> None:
    records = [
        Record(
            "group",
            "doctor",
            False,
            Outcome.FIXED,
            speedup=40.0,
            index_mb=2.0,
            model_calls=4,
            tokens=900,
        ),
        Record("by_id", "doctor", True, Outcome.LEFT_ALONE, model_calls=2, tokens=500),
        Record("group", "plain", False, Outcome.WRONG_ROWS, speedup=3.0, model_calls=1, tokens=400),
        Record("by_id", "plain", True, Outcome.UNNEEDED, index_mb=5.0, model_calls=1, tokens=400),
    ]

    markdown = bench.scorecard_markdown(records, [CASE, CONTROL])

    assert "| doctor | 1/1 | 40.0x | 0 | 0 | 1/1 | 2.0 MB | 3.0 | 700 | 0.0 |" in markdown
    assert "| plain | 0/1 | - | 1 | 0 | 0/1 | 0.0 MB | 1.0 | 400 | 0.0 |" in markdown
    assert "| Items in a group | 40.0x | wrong rows |" in markdown
    assert "| One item (control) | left alone | unneeded change |" in markdown
