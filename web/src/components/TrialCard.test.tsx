import { render, screen } from '@testing-library/react'
import type { Trial, TrialResult } from '../types'
import { trialStatus } from '../trial'
import { TrialCard } from './TrialCard'

const result: TrialResult = {
  verdict: 'faster',
  results: 'identical',
  proven: true,
  speedup: 11878,
  before_ms: 1176,
  after_ms: 0.099,
  before_rows: 25,
  after_rows: 25,
  indexes: [{ name: 'posts_parent_id_idx', size_bytes: 3.4 * 1024 ** 2, build_ms: 120 }],
  scans_after: [],
}
const trial: Trial = {
  id: 1,
  indexes: ['CREATE INDEX ON posts (parent_id)'],
  rewrite: null,
  result,
  error: null,
}

test.each<[string, Partial<Trial>, string]>([
  ['still testing', { result: null }, 'Testing in the lab…'],
  ['failed', { result: null, error: 'relation does not exist' }, 'Failed'],
  ['proven', {}, 'Proven'],
  [
    'faster but changes the rows',
    { result: { ...result, proven: false, results: 'different rows' } },
    'Changes the answer',
  ],
  ['slower', { result: { ...result, proven: false, verdict: 'slower', speedup: 0.5 } }, 'Slower'],
  [
    'faster by under a millisecond',
    { result: { ...result, proven: false, verdict: 'too small to matter' } },
    'Too small to matter',
  ],
])('a trial that is %s is labeled clearly', (_, change, label) => {
  expect(trialStatus({ ...trial, ...change }).label).toBe(label)
})

test('shows the measured numbers for a proven fix', () => {
  render(<TrialCard trial={trial} recommended />)

  expect(screen.getByText('11,878× faster')).toBeInTheDocument()
  expect(screen.getByText('1,176.0 ms')).toBeInTheDocument()
  expect(screen.getByText('0.10 ms')).toBeInTheDocument()
  expect(screen.getByText('Same 25 rows')).toBeInTheDocument()
  expect(screen.getByText('3.4 MB of new indexes')).toBeInTheDocument()
  expect(screen.getByText('Recommended')).toBeInTheDocument()
})
