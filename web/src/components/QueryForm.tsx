import { PostgreSQL, sql } from '@codemirror/lang-sql'
import CodeMirror from '@uiw/react-codemirror'
import { useSyncExternalStore } from 'react'
import type { Config } from '../types'

const darkScheme = window.matchMedia('(prefers-color-scheme: dark)')
const subscribe = (onChange: () => void) => {
  darkScheme.addEventListener('change', onChange)
  return () => darkScheme.removeEventListener('change', onChange)
}

interface Props {
  config: Config
  query: string
  onQueryChange: (query: string) => void
  model: string
  onModelChange: (model: string) => void
  onSubmit: () => void
  busy: boolean
  replay?: boolean // Only the recorded examples can be replayed, so the query can't be edited.
}

export function QueryForm({
  config,
  query,
  onQueryChange,
  model,
  onModelChange,
  onSubmit,
  busy,
  replay = false,
}: Props) {
  const dark = useSyncExternalStore(subscribe, () => darkScheme.matches)
  const noModels = config.models.length === 0

  return (
    <form
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="text-sm text-slate-500 dark:text-slate-400">Try an example:</span>
        {config.examples.map((example) => (
          <button
            key={example.name}
            type="button"
            disabled={busy}
            onClick={() => onQueryChange(example.sql)}
            className="rounded-full border border-slate-200 px-3 py-1 text-sm hover:border-slate-400 disabled:opacity-50 dark:border-slate-700 dark:hover:border-slate-500"
          >
            {example.title.replace(/\.$/, '')}
          </button>
        ))}
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 text-[13px] dark:border-slate-700">
        <CodeMirror
          value={query}
          onChange={onQueryChange}
          extensions={[sql({ dialect: PostgreSQL })]}
          theme={dark ? 'dark' : 'light'}
          height="220px"
          aria-label="Slow SQL query"
          editable={!replay}
          readOnly={replay}
          basicSetup={{ foldGutter: false, highlightActiveLine: false }}
        />
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
          Model
          <select
            value={model}
            onChange={(event) => onModelChange(event.target.value)}
            disabled={busy || noModels}
            className="rounded-md border border-slate-300 bg-white px-2 py-1.5 dark:border-slate-700 dark:bg-slate-800"
          >
            {config.models.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          disabled={busy || noModels || query.trim() === ''}
          className="ml-auto rounded-lg bg-emerald-600 px-5 py-2 font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {replay ? (busy ? 'Replaying…' : 'Replay diagnosis') : busy ? 'Diagnosing…' : 'Diagnose'}
        </button>
      </div>
      {noModels && (
        <p className="mt-3 text-sm text-amber-700 dark:text-amber-400">
          No model is available: add a GOOGLE_API_KEY or GROQ_API_KEY to the server's .env file.
        </p>
      )}
    </form>
  )
}
