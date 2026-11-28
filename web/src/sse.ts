// A small parser for server-sent events. The browser's EventSource only does GET requests, and
// starting a diagnosis is a POST, so the stream is read with fetch and parsed here.

export interface SseMessage {
  event: string
  data: string
}

/** Returns a function that takes raw chunks of the stream and returns the complete messages. */
export function createSseParser(): (chunk: string) => SseMessage[] {
  let buffer = ''
  return (chunk) => {
    buffer += chunk.replaceAll('\r\n', '\n')
    const blocks = buffer.split('\n\n')
    buffer = blocks.pop() ?? '' // The last block may still be incomplete.
    return blocks.flatMap((block) => {
      let event = 'message'
      const data: string[] = []
      for (const line of block.split('\n')) {
        if (line.startsWith(':')) continue // A comment, such as a keep-alive ping.
        const colon = line.indexOf(':')
        const field = colon === -1 ? line : line.slice(0, colon)
        const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
        if (field === 'event') event = value
        else if (field === 'data') data.push(value)
      }
      return data.length > 0 ? [{ event, data: data.join('\n') }] : []
    })
  }
}
