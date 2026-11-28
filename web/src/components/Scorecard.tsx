import type { ScoreRow, ScoreRun } from '../types'

const NAMES: Record<string, string> = {
  reference: 'Reference fixes (by hand)',
  dexter: 'Dexter (index advisor)',
  plain: 'Plain AI (one answer, no lab)',
  doctor: 'The doctor',
}

export function Scorecard({ rows, modelLabel }: { rows: ScoreRow[]; modelLabel: string }) {
  return (
    <section className="mt-12">
      <h2 className="text-xl font-bold tracking-tight">Scorecard</h2>
      <p className="mt-2 max-w-3xl text-sm leading-relaxed text-slate-600 dark:text-slate-300">
        16 realistic slow queries on this database, 3 of them already fine. Each system's fixes were judged by
        the lab: a query counts as fixed when its fix is proven at least 2× faster with identical rows, and
        also helps the same query with other values. Plain AI and the doctor used {modelLabel}; two runs each.
      </p>
      <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
            <tr>
              <th className="px-4 py-2 font-medium">System</th>
              <th className="px-4 py-2 font-medium">Fixed</th>
              <th className="px-4 py-2 font-medium">Wrong rows</th>
              <th className="px-4 py-2 font-medium">Controls left alone</th>
              <th className="px-4 py-2 font-medium">Cost per query</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.system}
                className={`border-b border-slate-100 last:border-0 dark:border-slate-800 ${
                  row.system === 'doctor' ? 'font-semibold' : ''
                }`}
              >
                <td className="px-4 py-2">{NAMES[row.system] ?? row.system}</td>
                <td className="px-4 py-2 tabular-nums">
                  {perRun(row.runs, (run) => `${run.fixed}/${run.fixable}`)}
                </td>
                <td className="px-4 py-2 tabular-nums">
                  {perRun(row.runs, (run) => String(run.wrong_rows))}
                </td>
                <td className="px-4 py-2 tabular-nums">
                  {perRun(row.runs, (run) => `${run.left_alone}/${run.controls}`)}
                </td>
                <td className="px-4 py-2 tabular-nums">{cost(row)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** One value when every run agrees ("13/13"), otherwise each run's ("12/13 and 13/13"). */
function perRun(runs: ScoreRun[], show: (run: ScoreRun) => string): string {
  const values = runs.map(show)
  return new Set(values).size === 1 ? values[0] : values.join(' and ')
}

function cost({ model_calls, tokens, seconds }: ScoreRow): string {
  if (model_calls > 0) {
    return `${model_calls.toFixed(1)} model calls, ${(tokens / 1000).toFixed(1)}K tokens, ${seconds.toFixed(1)} s`
  }
  return seconds > 0.05 ? `${seconds.toFixed(1)} s` : '-'
}
