from pathlib import Path

import psycopg
import pytest
from pydantic_ai import RunUsage

from query_doctor import cli, doctor, lab, report

PLAN = {"Plan": {"Node Type": "Seq Scan", "Relation Name": "items"}}
GROUP_INDEX = "CREATE INDEX ON items (group_id)"


def measurement(samples_ms: tuple[float, ...], rows: tuple[lab.Row, ...]) -> lab.Measurement:
    return lab.Measurement(samples_ms, PLAN, rows)


@pytest.fixture(scope="module")
def database_url(conn: psycopg.Connection) -> str:
    conn.execute(
        "CREATE TABLE items AS SELECT g AS id, g % 100 AS group_id FROM generate_series(1, 20000) g"
    )
    conn.execute("ANALYZE items")
    return f"dbname={conn.info.dbname}"


@pytest.fixture
def query_file(tmp_path: Path) -> Path:
    path = tmp_path / "query.sql"
    path.write_text("SELECT id FROM items WHERE group_id = 7 ORDER BY id;\n")
    return path


def test_report_rejects_a_rewrite_that_changes_the_rows() -> None:
    comparison = lab.Comparison(
        measurement((100.0, 110.0), ((1,), (2,))),
        measurement((5.0, 6.0), ((1,),)),
        rewritten=True,
    )

    text = report.comparison(comparison)

    assert "DIFFERENT ROWS: the rewrite changes the answer, so don't use it" in text
    assert "faster, 19.1x" in text


def test_report_explains_different_rows_after_an_index_as_an_unstable_query() -> None:
    index = lab.TrialIndex("items_group_id_idx", 1024**2, 12.0, usable=True)
    comparison = lab.Comparison(
        measurement((100.0,), ((1,),)), measurement((5.0,), ((2,),)), (index,)
    )

    text = report.comparison(comparison)

    assert "items_group_id_idx: 1.0 MB, built in 12 ms" in text
    assert "the query's output isn't fully determined" in text


def test_try_index_prints_a_report(
    database_url: str, query_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(
        [
            *("try-fix", str(query_file), "--index", GROUP_INDEX),
            *("--runs", "1", "--database-url", database_url),
        ]
    )

    output = capsys.readouterr().out
    assert "Index   items_group_id_idx" in output
    assert "Results identical" in output


def test_errors_exit_with_a_message(
    database_url: str, query_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(
            [
                *("try-fix", str(query_file), "--index", "DROP TABLE items"),
                *("--database-url", database_url),
            ]
        )

    assert exit_info.value.code == 1
    assert "error: not a CREATE INDEX statement: DROP TABLE items" in capsys.readouterr().err


def test_diagnosis_report_shows_the_labs_numbers_for_the_recommended_fix() -> None:
    index = lab.TrialIndex("items_group_id_idx", 3 * 1024**2, 40.0, usable=True)
    comparison = lab.Comparison(
        measurement((200.0, 210.0), ((1,),)), measurement((5.0, 6.0), ((1,),)), (index,)
    )
    trial = doctor.Trial(1, (GROUP_INDEX,), None, comparison)
    diagnosis = doctor.Diagnosis(
        problem="It reads every row.", recommended_trial=1, explanation="The index finds them."
    )
    result = doctor.Result(
        diagnosis,
        (trial,),
        "scripted",
        RunUsage(requests=2, input_tokens=900, output_tokens=100),
        3,
    )

    text = report.diagnosis(result)

    assert text.splitlines() == [
        "Problem   It reads every row.",
        "Fix       trial 1",
        "          CREATE INDEX ON items (group_id);",
        "Measured  205.0 ms -> 5.5 ms median, 37.3x faster (every run with the fix beat every run "
        "without it)",
        "          rows identical, new indexes 3.0 MB",
        "Why       The index finds them.",
        "Cost      2 model calls, 1,000 tokens, 1 trials, 3 s",
    ]
