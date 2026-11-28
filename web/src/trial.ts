import type { Trial } from './types'

export type Tone = 'emerald' | 'amber' | 'rose' | 'slate'

export function trialStatus(trial: Trial): { label: string; tone: Tone } {
  const { result, error } = trial
  if (error !== null) return { label: 'Failed', tone: 'rose' }
  if (result === null) return { label: 'Testing in the lab…', tone: 'amber' }
  if (result.proven) return { label: 'Proven', tone: 'emerald' }
  if (result.results === 'different rows') return { label: 'Changes the answer', tone: 'rose' }
  if (result.results === 'same rows, different order') return { label: 'Changes the order', tone: 'rose' }
  if (result.verdict === 'inconclusive') return { label: 'Inconclusive', tone: 'amber' }
  if (result.verdict === 'too small to matter') return { label: 'Too small to matter', tone: 'slate' }
  if (result.verdict === 'slower') return { label: 'Slower', tone: 'slate' }
  return { label: 'No clear difference', tone: 'slate' }
}

/** The fix a trial tests, as runnable SQL: its CREATE INDEX statements, then any rewrite. */
export function fixSql(indexes: string[], rewrite: string | null): string {
  const statements = indexes.map((statement) => `${statement.trim().replace(/;$/, '')};`)
  if (rewrite !== null) statements.push(`-- Rewritten query:\n${rewrite.trim()}`)
  return statements.join('\n')
}
