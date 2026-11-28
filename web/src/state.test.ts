import { initialState, reducer, type RunState } from './state'
import type { Trial } from './types'

const testing: Trial = { id: 1, indexes: ['CREATE INDEX ON t (a)'], rewrite: null, result: null, error: null }

test('a trial is replaced when the lab finishes it, and trials stay in order', () => {
  let state: RunState = reducer(initialState, { type: 'start' })
  state = reducer(state, { type: 'trial', trial: { ...testing, id: 2 } })
  state = reducer(state, { type: 'trial', trial: testing })
  state = reducer(state, { type: 'trial', trial: { ...testing, error: 'boom' } })

  expect(state.trials.map((trial) => [trial.id, trial.error])).toEqual([
    [1, 'boom'],
    [2, null],
  ])
})

test('starting again clears the previous run', () => {
  const finished: RunState = { ...initialState, phase: 'done', trials: [testing], context: 'plan' }

  expect(reducer(finished, { type: 'start' })).toEqual({ ...initialState, phase: 'running' })
})

test('a stream that ends early is reported as a failure', () => {
  const running = reducer(initialState, { type: 'start' })

  const ended = reducer(running, { type: 'stream-ended' })

  expect(ended.phase).toBe('failed')
  expect(ended.error).toMatch(/closed before the diagnosis finished/)
})

test('a stream that ends after the diagnosis stays done', () => {
  const done: RunState = { ...initialState, phase: 'done' }

  expect(reducer(done, { type: 'stream-ended' })).toBe(done)
})
