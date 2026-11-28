import { formatMegabytes, formatMs, formatRatio } from './format'

test.each([
  [1.023, '1.02×'],
  [8.66, '8.7×'],
  [16501.6, '16,502×'],
])('formatRatio(%s) is %s', (ratio, text) => {
  expect(formatRatio(ratio)).toBe(text)
})

test('formatMs adds decimals only below a millisecond', () => {
  expect(formatMs(45.24)).toBe('45.2 ms')
  expect(formatMs(43.7, 1204.1)).toBe('43.7-1,204.1 ms')
  expect(formatMs(0.054, 0.061)).toBe('0.05-0.06 ms')
})

test('formatMegabytes', () => {
  expect(formatMegabytes(6.4 * 1024 ** 2)).toBe('6.4 MB')
})
