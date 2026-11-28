import { useEffect, useReducer, useState } from 'react'
import { fetchConfig, streamDiagnosis } from './api'
import { DiagnosisCard } from './components/DiagnosisCard'
import { QueryForm } from './components/QueryForm'
import { Scorecard } from './components/Scorecard'
import { TrialCard } from './components/TrialCard'
import { replayConfig, replayDiagnosis } from './replay'
import { initialState, reducer, type RunState } from './state'
import type { Config, ReplayData, ServerEvent } from './types'

/** The live app talks to the API. With `replay`, it plays back recorded diagnoses instead, so it
 * can be hosted as plain files. */
export function App({ replay }: { replay?: ReplayData }) {
  const [config, setConfig] = useState<Config | null>(replay ? replayConfig(replay) : null)
  const [configError, setConfigError] = useState<string | null>(null)
  const [query, setQuery] = useState(replay?.recordings[0]?.example.sql ?? '')
  const [model, setModel] = useState(replay?.model ?? '')
  const [run, dispatch] = useReducer(reducer, initialState)

  useEffect(() => {
    if (replay) return
    fetchConfig()
      .then((loaded) => {
        setConfig(loaded)
        setModel(loaded.default_model ?? '')
        setQuery(loaded.examples[0]?.sql ?? '')
      })
      .catch((error: unknown) => setConfigError(String(error)))
  }, [replay])

  function events(): AsyncGenerator<ServerEvent> {
    if (!replay) return streamDiagnosis(query, model)
    const recording = replay.recordings.find((candidate) => candidate.example.sql === query)
    if (recording === undefined) throw new Error('There is no recording of this query.')
    return replayDiagnosis(recording)
  }

  async function diagnose() {
    dispatch({ type: 'start' })
    try {
      for await (const event of events()) dispatch(event)
      dispatch({ type: 'stream-ended' })
    } catch (error) {
      dispatch({ type: 'error', message: error instanceof Error ? error.message : String(error) })
    }
  }

  const busy = run.phase === 'running' || run.phase === 'queued'

  return (
    <div className="mx-auto max-w-4xl px-4 py-10 sm:px-6">
      <header className="mb-8">
        <div className="flex items-center gap-3">
          <Logo />
          <h1 className="text-2xl font-bold tracking-tight">Postgres Query Doctor</h1>
        </div>
        <p className="mt-3 max-w-2xl text-slate-600 dark:text-slate-300">
          Paste a slow query. An AI proposes indexes and rewrites; a lab builds each one on a sandbox, times
          it for real, checks the rows didn't change, and rolls it back. Only proven fixes are recommended.
        </p>
      </header>

      {replay && <ReplayNotice replay={replay} />}

      {configError !== null && (
        <Alert>Couldn't reach the API ({configError}). Is `query-doctor serve` running?</Alert>
      )}
      {config === null && configError === null && <p className="text-slate-500">Loading…</p>}
      {config !== null && (
        <QueryForm
          config={config}
          query={query}
          onQueryChange={setQuery}
          model={model}
          onModelChange={setModel}
          onSubmit={diagnose}
          busy={busy}
          replay={replay !== undefined}
        />
      )}

      {run.phase !== 'idle' && <Timeline run={run} />}

      {replay && <Scorecard rows={replay.scorecard} modelLabel={replay.model_label} />}

      <footer className="mt-16 border-t border-slate-200 pt-6 text-xs leading-relaxed text-slate-500 dark:border-slate-800 dark:text-slate-400">
        Demo data: the{' '}
        <a className="underline" href="https://dba.stackexchange.com">
          dba.stackexchange.com
        </a>{' '}
        data dump by its users, licensed{' '}
        <a className="underline" href="https://creativecommons.org/licenses/by-sa/4.0/">
          CC BY-SA 4.0
        </a>
        .{' '}
        {replay
          ? 'These diagnoses were recorded from real runs; nothing you do here runs a query or calls a model.'
          : 'Queries you diagnose are sent to the AI model you pick. Every fix is tested on a sandbox copy and rolled back.'}
      </footer>
    </div>
  )
}

function ReplayNotice({ replay }: { replay: ReplayData }) {
  const recordedOn = new Date(`${replay.recorded_on}T00:00:00`).toLocaleDateString('en-US', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
  const source = import.meta.env.VITE_SOURCE_URL as string | undefined
  return (
    <p className="mb-6 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm leading-relaxed text-sky-900 dark:border-sky-500/30 dark:bg-sky-500/10 dark:text-sky-200">
      You're watching <strong>recordings of real diagnoses</strong>, made with {replay.model_label} on the
      demo database on {recordedOn}. The waits between steps are shortened. To diagnose your own queries, run
      the project yourself
      {source ? (
        <>
          {' '}
          (
          <a className="underline" href={source}>
            source and instructions
          </a>
          ).
        </>
      ) : (
        '.'
      )}
    </p>
  )
}

function Timeline({ run }: { run: RunState }) {
  const testing = run.trials.some((trial) => trial.result === null && trial.error === null)
  const recommended = run.diagnosis?.recommended_trial ?? null

  return (
    <section className="mt-8 space-y-4" aria-live="polite">
      {run.phase === 'queued' && <Step>Waiting for the lab: another diagnosis is running.</Step>}
      {run.context === null ? (
        run.phase === 'running' && <Step busy>Reading the query plan and table statistics…</Step>
      ) : (
        <details className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm dark:border-slate-800 dark:bg-slate-900">
          <summary className="cursor-pointer text-slate-600 dark:text-slate-300">
            ✓ Read the query plan and table statistics. <span className="underline">What the AI sees</span>
          </summary>
          <pre className="mt-3 max-h-96 overflow-auto font-mono text-xs leading-relaxed whitespace-pre text-slate-700 dark:text-slate-300">
            {run.context}
          </pre>
        </details>
      )}

      {run.trials.map((trial) => (
        <TrialCard key={trial.id} trial={trial} recommended={trial.id === recommended} />
      ))}

      {run.phase === 'running' && run.context !== null && !testing && (
        <Step busy>
          {run.trials.length === 0 ? 'The AI is reading the plan…' : 'The AI is weighing the results…'}
        </Step>
      )}

      {run.diagnosis !== null && (
        <DiagnosisCard
          diagnosis={run.diagnosis}
          trial={run.trials.find((trial) => trial.id === recommended) ?? null}
        />
      )}
      {run.error !== null && <Alert>{run.error}</Alert>}
    </section>
  )
}

function Step({ children, busy = false }: { children: React.ReactNode; busy?: boolean }) {
  return (
    <p className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
      {busy && <span className="size-2 animate-ping rounded-full bg-amber-500" />}
      {children}
    </p>
  )
}

function Alert({ children }: { children: React.ReactNode }) {
  return (
    <p
      role="alert"
      className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300"
    >
      {children}
    </p>
  )
}

function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="size-9" aria-hidden="true">
      <rect width="32" height="32" rx="8" className="fill-emerald-600" />
      <polyline
        points="4,17 10,17 13,9 18,24 21,14 23,17 28,17"
        fill="none"
        stroke="white"
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}
