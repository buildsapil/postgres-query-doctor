import { useState } from 'react'

export function SqlBlock({ sql, copyable = false }: { sql: string; copyable?: boolean }) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    await navigator.clipboard.writeText(sql)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }

  return (
    <div className="relative">
      <pre className="overflow-x-auto rounded-lg bg-slate-900 px-4 py-3 font-mono text-[13px] leading-relaxed text-slate-100 dark:bg-black/40">
        {sql}
      </pre>
      {copyable && (
        <button
          type="button"
          onClick={copy}
          className="absolute top-2 right-2 rounded-md bg-white/10 px-2 py-1 text-xs font-medium text-slate-200 hover:bg-white/20"
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      )}
    </div>
  )
}
