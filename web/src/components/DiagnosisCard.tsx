import { formatMegabytes, formatMs, formatRatio } from '../format'
import type { Diagnosis, Trial } from '../types'
import { fixSql } from '../trial'
import { SqlBlock } from './SqlBlock'

export function DiagnosisCard({ diagnosis, trial }: { diagnosis: Diagnosis; trial: Trial | null }) {
  const result = trial?.result ?? null
  const indexBytes = result?.indexes.reduce((total, index) => total + index.size_bytes, 0) ?? 0

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
      {trial !== null && result !== null ? (
        <>
          <p className="text-sm font-medium text-emerald-700 dark:text-emerald-400">Proven fix</p>
          <h2 className="mt-1 text-4xl font-bold tracking-tight">{formatRatio(result.speedup)} faster</h2>
          <p className="mt-2 text-slate-600 dark:text-slate-300">
            {formatMs(result.before_ms)} → {formatMs(result.after_ms)} median · same{' '}
            {result.before_rows.toLocaleString('en-US')} rows
            {result.indexes.length > 0 && ` · ${formatMegabytes(indexBytes)} of new indexes`}
          </p>
          <div className="mt-5">
            <SqlBlock sql={fixSql(trial.indexes, trial.rewrite)} copyable />
          </div>
        </>
      ) : (
        <>
          <p className="text-sm font-medium text-slate-500">Diagnosis</p>
          <h2 className="mt-1 text-3xl font-bold tracking-tight">No proven fix</h2>
        </>
      )}

      <dl className="mt-6 space-y-4 text-[15px] leading-relaxed">
        <div>
          <dt className="font-semibold">What's slow</dt>
          <dd className="text-slate-700 dark:text-slate-300">{diagnosis.problem}</dd>
        </div>
        <div>
          <dt className="font-semibold">{result !== null ? 'Why the fix works' : 'Why nothing helped'}</dt>
          <dd className="text-slate-700 dark:text-slate-300">{diagnosis.explanation}</dd>
        </div>
      </dl>

      <p className="mt-6 border-t border-slate-200 pt-4 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
        {diagnosis.model_calls} model calls · {diagnosis.tokens.toLocaleString('en-US')} tokens ·{' '}
        {Math.round(diagnosis.seconds)} s · {diagnosis.model}. Every number above was measured by the lab, not
        written by the model.
      </p>
    </section>
  )
}
