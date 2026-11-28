import { toServerEvent } from './api'
import type { Config, Recording, ReplayData, ServerEvent } from './types'

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/** Plays a recorded diagnosis back with its original pacing, but long waits shortened to
 * `maxGapMs`, so a minute-long diagnosis replays in seconds. */
export async function* replayDiagnosis(
  recording: Recording,
  maxGapMs = 1500,
  wait: (ms: number) => Promise<void> = sleep,
): AsyncGenerator<ServerEvent> {
  let previousMs = 0
  for (const { at_ms, event, data } of recording.events) {
    await wait(Math.min(at_ms - previousMs, maxGapMs))
    previousMs = at_ms
    yield toServerEvent({ event, data: JSON.stringify(data) })
  }
}

export function replayConfig(replay: ReplayData): Config {
  return {
    models: [{ id: replay.model, label: replay.model_label }],
    default_model: replay.model,
    examples: replay.recordings.map((recording) => recording.example),
  }
}
