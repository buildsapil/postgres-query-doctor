// The shapes the Python API sends (see src/query_doctor/api.py). Field names match its JSON.

export interface ModelOption {
  id: string
  label: string
}

export interface Example {
  name: string
  title: string
  sql: string
}

export interface Config {
  models: ModelOption[]
  default_model: string | null
  examples: Example[]
}

export type Verdict = 'faster' | 'too small to matter' | 'slower' | 'no clear difference' | 'inconclusive'
export type Results = 'identical' | 'same rows, different order' | 'different rows'

export interface IndexResult {
  name: string
  size_bytes: number
  build_ms: number
}

export interface TrialResult {
  verdict: Verdict
  results: Results
  proven: boolean
  speedup: number
  before_ms: number
  after_ms: number
  before_rows: number
  after_rows: number
  indexes: IndexResult[]
  scans_after: string[]
}

export interface Trial {
  id: number
  indexes: string[]
  rewrite: string | null
  result: TrialResult | null // null while the lab is testing it, or if it failed
  error: string | null
}

export interface Diagnosis {
  problem: string
  explanation: string
  recommended_trial: number | null
  model: string
  model_calls: number
  tokens: number
  seconds: number
}

export type ServerEvent =
  | { type: 'queued' }
  | { type: 'context'; text: string }
  | { type: 'trial'; trial: Trial }
  | { type: 'diagnosis'; diagnosis: Diagnosis }
  | { type: 'error'; message: string }

// The static replay demo: real diagnoses recorded by deploy/record_replay.py, plus the scorecard.

export interface RecordedEvent {
  at_ms: number // when the live API sent it, from the start of the diagnosis
  event: string
  data: unknown
}

export interface Recording {
  example: Example
  events: RecordedEvent[]
}

export interface ScoreRun {
  fixed: number
  fixable: number
  wrong_rows: number
  one_value_only: number
  left_alone: number
  controls: number
}

export interface ScoreRow {
  system: string
  runs: ScoreRun[]
  model_calls: number // averages per query
  tokens: number
  seconds: number
}

export interface ReplayData {
  model: string
  model_label: string
  recorded_on: string
  recordings: Recording[]
  scorecard: ScoreRow[]
}
