import { createSseParser } from './sse'

test('parses events split across chunks', () => {
  const parse = createSseParser()

  expect(parse('event: trial\ndata: {"id"')).toEqual([])
  expect(parse(': 1}\n\nevent: diagnosis\r\ndata: {}\r\n\r\n')).toEqual([
    { event: 'trial', data: '{"id": 1}' },
    { event: 'diagnosis', data: '{}' },
  ])
})

test('skips keep-alive comments and joins multi-line data', () => {
  const parse = createSseParser()

  expect(parse(': ping\n\ndata: line one\ndata: line two\n\n')).toEqual([
    { event: 'message', data: 'line one\nline two' },
  ])
})
