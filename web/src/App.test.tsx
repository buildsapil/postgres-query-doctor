import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { App } from './App'
import type { Config, ReplayData } from './types'

const config: Config = {
  models: [{ id: 'google:gemini-3.5-flash-lite', label: 'Gemini 3.5 Flash-Lite' }],
  default_model: 'google:gemini-3.5-flash-lite',
  examples: [{ name: 'top_answers', title: "A user's top answers.", sql: 'SELECT 1' }],
}

const trial = { id: 1, indexes: ['CREATE INDEX ON posts (owner_user_id)'], rewrite: null, error: null }
const stream = [
  ['context', { text: 'Seq Scan on posts' }],
  ['trial', { ...trial, result: null }],
  [
    'trial',
    {
      ...trial,
      result: {
        verdict: 'faster',
        results: 'identical',
        proven: true,
        speedup: 8.6,
        before_ms: 45.8,
        after_ms: 5.3,
        before_rows: 10,
        after_rows: 10,
        indexes: [],
        scans_after: [],
      },
    },
  ],
  [
    'diagnosis',
    {
      problem: 'Both tables are read in full.',
      explanation: 'The index finds the rows directly.',
      recommended_trial: 1,
      model: 'gemini-3.5-flash-lite',
      model_calls: 3,
      tokens: 9000,
      seconds: 12,
    },
  ],
]

function sseResponse(events: (string | object)[][]): Response {
  const text = events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('')
  return new Response(text, { headers: { 'Content-Type': 'text/event-stream' } })
}

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => (url === '/api/config' ? Response.json(config) : sseResponse(stream))),
  )
})

afterEach(() => vi.unstubAllGlobals())

test('runs a diagnosis and shows the trials and the proven fix', async () => {
  render(<App />)

  await userEvent.click(await screen.findByRole('button', { name: 'Diagnose' }))

  expect(await screen.findByText('8.6× faster', { selector: 'h2' })).toBeInTheDocument()
  expect(screen.getByText('Trial 1')).toBeInTheDocument()
  expect(screen.getByText('Proven')).toBeInTheDocument()
  expect(screen.getByText('Both tables are read in full.')).toBeInTheDocument()
  expect(screen.getByText(/3 model calls · 9,000 tokens/)).toBeInTheDocument()
  const [, request] = vi.mocked(fetch).mock.calls[1] as [string, RequestInit]
  expect(JSON.parse(request.body as string)).toEqual({
    query: 'SELECT 1',
    model: 'google:gemini-3.5-flash-lite',
  })
})

test('shows why a diagnosis could not start', async () => {
  vi.mocked(fetch).mockImplementation(async (url) =>
    url === '/api/config'
      ? Response.json(config)
      : Response.json({ detail: 'unknown or unavailable model: x' }, { status: 422 }),
  )
  render(<App />)

  await userEvent.click(await screen.findByRole('button', { name: 'Diagnose' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('unknown or unavailable model: x')
})

test('replays a recorded diagnosis without calling the API', async () => {
  const replay: ReplayData = {
    model: 'google:gemini-3.5-flash-lite',
    model_label: 'Gemini 3.5 Flash-Lite',
    recorded_on: '2026-10-05',
    recordings: [
      {
        example: config.examples[0],
        events: stream.map(([event, data], i) => ({ at_ms: i * 5, event: event as string, data })),
      },
    ],
    scorecard: [
      {
        system: 'doctor',
        runs: [
          { fixed: 13, fixable: 13, wrong_rows: 0, one_value_only: 0, left_alone: 3, controls: 3 },
          { fixed: 13, fixable: 13, wrong_rows: 0, one_value_only: 0, left_alone: 3, controls: 3 },
        ],
        model_calls: 2.9,
        tokens: 5600,
        seconds: 7.7,
      },
    ],
  }
  render(<App replay={replay} />)

  expect(screen.getByText(/recordings of real diagnoses/)).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Replay diagnosis' }))

  expect(await screen.findByText('8.6× faster', { selector: 'h2' })).toBeInTheDocument()
  expect(screen.getByRole('row', { name: /The doctor 13\/13 0 3\/3/ })).toBeInTheDocument()
  expect(fetch).not.toHaveBeenCalled()
})
