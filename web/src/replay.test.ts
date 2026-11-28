import { replayConfig, replayDiagnosis } from './replay'
import type { Recording, ReplayData } from './types'

const recording: Recording = {
  example: { name: 'top_answers', title: "A user's top answers.", sql: 'SELECT 1' },
  events: [
    { at_ms: 900, event: 'context', data: { text: 'plan' } },
    { at_ms: 1400, event: 'trial', data: { id: 1, indexes: [], rewrite: null, result: null, error: null } },
    { at_ms: 31_400, event: 'diagnosis', data: { problem: 'p', recommended_trial: null } },
  ],
}

test('replays the events in order, with long waits shortened', async () => {
  const waits: number[] = []
  const wait = async (ms: number) => {
    waits.push(ms)
  }

  const events = []
  for await (const event of replayDiagnosis(recording, 1500, wait)) events.push(event.type)

  expect(events).toEqual(['context', 'trial', 'diagnosis'])
  expect(waits).toEqual([900, 500, 1500])
})

test('the recordings become the examples to choose from', () => {
  const replay: ReplayData = {
    model: 'google:gemini-3.5-flash-lite',
    model_label: 'Gemini 3.5 Flash-Lite',
    recorded_on: '2026-10-05',
    recordings: [recording],
    scorecard: [],
  }

  expect(replayConfig(replay)).toEqual({
    models: [{ id: 'google:gemini-3.5-flash-lite', label: 'Gemini 3.5 Flash-Lite' }],
    default_model: 'google:gemini-3.5-flash-lite',
    examples: [recording.example],
  })
})
