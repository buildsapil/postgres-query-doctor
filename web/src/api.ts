import { createSseParser, type SseMessage } from './sse'
import type { Config, ServerEvent } from './types'

export async function fetchConfig(): Promise<Config> {
  const response = await fetch('/api/config')
  if (!response.ok) throw new Error(await errorMessage(response))
  return response.json()
}

/** Start a diagnosis and yield its events as they arrive. */
export async function* streamDiagnosis(
  query: string,
  model: string,
  signal?: AbortSignal,
): AsyncGenerator<ServerEvent> {
  const response = await fetch('/api/diagnose', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, model }),
    signal,
  })
  if (!response.ok || response.body === null) throw new Error(await errorMessage(response))

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  const parse = createSseParser()
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    for (const message of parse(value)) yield toServerEvent(message)
  }
}

export function toServerEvent({ event, data }: SseMessage): ServerEvent {
  const payload = JSON.parse(data)
  switch (event) {
    case 'queued':
      return { type: 'queued' }
    case 'context':
      return { type: 'context', text: payload.text }
    case 'trial':
      return { type: 'trial', trial: payload }
    case 'diagnosis':
      return { type: 'diagnosis', diagnosis: payload }
    case 'error':
      return { type: 'error', message: payload.message }
    default:
      throw new Error(`unexpected event from the server: ${event}`)
  }
}

async function errorMessage(response: Response): Promise<string> {
  // FastAPI sends {"detail": "..."} for errors it raises, or a list of field errors for
  // requests that fail validation.
  const body = await response.json().catch(() => null)
  const detail = body?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((error) => error.msg).join('; ')
  return `The server answered ${response.status} ${response.statusText}`.trim()
}
