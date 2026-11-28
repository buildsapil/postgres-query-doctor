import { formatMegabytes, formatMs, formatRatio } from '../format'
import { fixSql, trialStatus, type Tone } from '../trial'
import type { Trial, TrialResult } from '../types'
import { SqlBlock } from './SqlBlock'

const TONES: Record<Tone, string> = {
  emerald: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300',
  amber: 'bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300',
  rose: 'bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-300',
  slate: 'bg-slate-100 text-slate-700 dark:bg-slate-500/15 dark:text-slate-300',
}

export function TrialCard({ trial, recommended }: { trial: Trial; recommended: boolean }) {
  const status = trialStatus(trial)
  return (
    <article
      className={`rounded-xl border bg-white p-4 shadow-sm dark:bg-slate-900 ${
        recommended
          ? 'border-emerald-400 ring-2 ring-emerald-400/30 dark:border-emerald-500'
          : 'border-slate-200 dark:border-slate-800'
      }`}
    >
      <header className="mb-3 flex items-center gap-2">
        <h3 className="font-semibold">Trial {trial.id}</h3>
        <span
          className={`rounded-full px-2 py-0.5 text-xs font-medium ${TONES[status.tone]} ${
            trial.result === null && trial.error === null ? 'animate-pulse' : ''
          }`}
        >
          {status.label}
        </span>
        {recommended && (
          <span className="ml-auto text-xs font-semibold tracking-wide text-emerald-700 uppercase dark:text-emerald-400">
            Recommended
          </span>
        )}
      </header>
      <SqlBlock sql={fixSql(trial.indexes, trial.rewrite)} />
      {trial.error !== null && <p className="mt-3 text-sm text-rose-700 dark:text-rose-400">{trial.error}</p>}
      {trial.result !== null && <Measurements result={trial.result} />}
    </article>
  )
}

function Measurements({ result }: { result: TrialResult }) {
  const afterWidth = Math.max((result.after_ms / Math.max(result.before_ms, result.after_ms)) * 100, 0.5)
  const beforeWidth = Math.max((result.before_ms / Math.max(result.before_ms, result.after_ms)) * 100, 0.5)
  const indexBytes = result.indexes.reduce((total, index) => total + index.size_bytes, 0)
  const ratio =
    result.speedup >= 1
      ? `${formatRatio(result.speedup)} faster`
      : `${formatRatio(1 / result.speedup)} slower`

  return (
    <div className="mt-4 space-y-3 text-sm">
      <div className="grid grid-cols-[4rem_1fr_auto] items-center gap-x-3 gap-y-1.5">
        <span className="text-slate-500 dark:text-slate-400">Before</span>
        <div
          className="h-2.5 rounded-full bg-slate-300 dark:bg-slate-600"
          style={{ width: `${beforeWidth}%` }}
        />
        <span className="font-mono tabular-nums">{formatMs(result.before_ms)}</span>
        <span className="text-slate-500 dark:text-slate-400">After</span>
        <div
          className={`h-2.5 rounded-full ${result.proven ? 'bg-emerald-500' : 'bg-slate-400'}`}
          style={{ width: `${afterWidth}%` }}
        />
        <span className="font-mono tabular-nums">{formatMs(result.after_ms)}</span>
      </div>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-slate-600 dark:text-slate-300">
        <span className="font-semibold text-slate-900 dark:text-slate-100">{ratio}</span>
        <span>{rowsText(result)}</span>
        {result.indexes.length > 0 && <span>{formatMegabytes(indexBytes)} of new indexes</span>}
      </p>
    </div>
  )
}

function rowsText({ results, before_rows, after_rows }: TrialResult): string {
  if (results === 'identical') return `Same ${before_rows.toLocaleString('en-US')} rows`
  if (results === 'same rows, different order') return 'Same rows, different order'
  return `Different rows: ${before_rows.toLocaleString('en-US')} before, ${after_rows.toLocaleString('en-US')} after`
}
