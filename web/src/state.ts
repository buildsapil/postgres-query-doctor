import type { Diagnosis, ServerEvent, Trial } from './types'

export type Phase = 'idle' | 'queued' | 'running' | 'done' | 'failed'

export interface RunState {
  phase: Phase
  context: string | null
  trials: Trial[]
  diagnosis: Diagnosis | null
  error: string | null
}

export type Action = ServerEvent | { type: 'start' } | { type: 'stream-ended' }

export const initialState: RunState = {
  phase: 'idle',
  context: null,
  trials: [],
  diagnosis: null,
  error: null,
}

export function reducer(state: RunState, action: Action): RunState {
  switch (action.type) {
    case 'start':
      return { ...initialState, phase: 'running' }
    case 'queued':
      return { ...state, phase: 'queued' }
    case 'context':
      return { ...state, phase: 'running', context: action.text }
    case 'trial': {
      // Each trial arrives twice: when the lab starts it, and when the lab is done with it.
      const others = state.trials.filter((trial) => trial.id !== action.trial.id)
      const trials = [...others, action.trial].sort((a, b) => a.id - b.id)
      return { ...state, phase: 'running', trials }
    }
    case 'diagnosis':
      return { ...state, phase: 'done', diagnosis: action.diagnosis }
    case 'error':
      return { ...state, phase: 'failed', error: action.message }
    case 'stream-ended':
      if (state.phase === 'done' || state.phase === 'failed') return state
      return {
        ...state,
        phase: 'failed',
        error: 'The connection closed before the diagnosis finished.',
      }
  }
}
