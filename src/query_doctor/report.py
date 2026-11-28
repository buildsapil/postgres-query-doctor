"""Plain-text reports of what the lab measured and what the doctor found.

Used by the command line and the MCP server, so people and AI tools read the same thing.
"""

import textwrap
from collections.abc import Sequence

from query_doctor import doctor, lab

LABEL_WIDTH = 10


def comparison(comparison: lab.Comparison) -> str:
    """What the lab measured for one fix, as `try-fix` prints it."""
    lines = []
    for label, measurement in (("Before", comparison.before), ("After", comparison.after)):
        samples = measurement.samples_ms
        lines.append(
            f"{label:<8}{lab.format_ms(measurement.median_ms)} median "
            f"({lab.format_ms(min(samples), max(samples))} over {len(samples)} runs), "
            f"{len(measurement.rows):,} rows"
        )
        lines.append(f"{'':<8}{'; '.join(lab.scans(measurement.plan['Plan']))}")
    for index in comparison.indexes:
        lines.append(
            f"{'Index':<8}{index.name}: {index.size_bytes / 1024**2:.1f} MB, "
            f"built in {index.build_ms:.0f} ms"
        )
    lines.append(f"{'Results':<8}{explain_results(comparison)}")
    lines.append(f"{'Verdict':<8}{explain_verdict(comparison)}")
    return "\n".join(lines)


def explain_results(comparison: lab.Comparison) -> str:
    match comparison.results:
        case lab.Results.IDENTICAL:
            return "identical: same rows in the same order"
        case lab.Results.SAME_ROWS_DIFFERENT_ORDER:
            return "same rows, different order: fine only if the query has no ORDER BY"
        case lab.Results.DIFFERENT_ROWS if not comparison.rewritten:
            return (
                "different rows: an index can't change the answer, so the query's output isn't "
                "fully determined (e.g. ties in ORDER BY ... LIMIT)"
            )
        case lab.Results.DIFFERENT_ROWS:
            return "DIFFERENT ROWS: the rewrite changes the answer, so don't use it"


def explain_verdict(comparison: lab.Comparison) -> str:
    match comparison.verdict:
        case lab.Verdict.FASTER:
            return (
                f"faster, {lab.format_ratio(comparison.speedup)} "
                "(every run with the fix beat every run without it)"
            )
        case lab.Verdict.TOO_SMALL:
            return (
                f"too small to matter: it saves under {lab.MIN_SAVING_MS:g} ms per run, which "
                "isn't worth an index and is too close to timing noise to prove"
            )
        case lab.Verdict.SLOWER:
            return (
                f"slower, {lab.format_ratio(1 / comparison.speedup)} "
                "(every run with the fix lost to every run without it)"
            )
        case lab.Verdict.NO_CLEAR_DIFFERENCE:
            return "no clear difference (the timed runs overlap)"
        case lab.Verdict.INCONCLUSIVE:
            return (
                "inconclusive: the table has recently updated rows, so Postgres won't use the "
                "trial index yet. Run VACUUM on the table and try again."
            )


def diagnosis(result: doctor.Result) -> str:
    """The doctor's finding, with the lab's numbers for the fix it recommends."""
    diagnosis, trial = result.diagnosis, result.recommended
    sections = [labeled("Problem", wrap(diagnosis.problem))]
    if trial is None or trial.comparison is None:
        sections.append(labeled("Fix", ["none proven"]))
    else:
        comparison = trial.comparison
        index_mb = sum(index.size_bytes for index in comparison.indexes) / 1024**2
        measured = [
            f"{lab.format_ms(comparison.before.median_ms)} -> "
            f"{lab.format_ms(comparison.after.median_ms)} median, "
            f"{lab.format_ratio(comparison.speedup)} faster "
            "(every run with the fix beat every run without it)",
            "rows identical" + (f", new indexes {index_mb:.1f} MB" if comparison.indexes else ""),
        ]
        sections += [
            labeled("Fix", [f"trial {trial.id}", *fix_lines(trial)]),
            labeled("Measured", measured),
        ]
    usage = result.usage
    sections += [
        labeled("Why", wrap(diagnosis.explanation)),
        labeled(
            "Cost",
            [
                f"{usage.requests} model calls, {usage.input_tokens + usage.output_tokens:,} "
                f"tokens, {len(result.trials)} trials, {result.seconds:.0f} s"
            ],
        ),
    ]
    return "\n".join(sections)


def fix_lines(trial: doctor.Trial) -> list[str]:
    lines = [f"{statement.strip().rstrip(';')};" for statement in trial.indexes]
    if trial.rewrite is not None:
        lines += ["rewrite:", *("  " + line for line in trial.rewrite.strip().splitlines())]
    return lines


def trial_outcome(trial: doctor.Trial) -> str:
    comparison = trial.comparison
    assert comparison is not None
    outcome = (
        f"{comparison.verdict}, {lab.format_ratio(comparison.speedup)}; rows: {comparison.results}"
    )
    return f"{outcome} (proven)" if trial.proven else outcome


def labeled(label: str, lines: Sequence[str]) -> str:
    """'Label     first line' with the rest of the lines indented under it."""
    pad = " " * LABEL_WIDTH
    return "\n".join(
        f"{label:<{LABEL_WIDTH}}{line}" if i == 0 else f"{pad}{line}"
        for i, line in enumerate(lines)
    )


def wrap(text: str) -> list[str]:
    return textwrap.wrap(text, width=100 - LABEL_WIDTH) or [""]
