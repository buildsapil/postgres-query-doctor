// Same rules as format_ms / format_ratio in the Python lab, so the UI and CLI agree.

const decimals = (digits: number) =>
  new Intl.NumberFormat('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })

/** '45.2 ms', '43.7-46.1 ms', '0.05 ms': two decimals only below a millisecond. */
export function formatMs(...valuesMs: number[]): string {
  const format = decimals(Math.max(...valuesMs) < 1 ? 2 : 1)
  return `${valuesMs.map((value) => format.format(value)).join('-')} ms`
}

/** '1.02×', '8.7×', '16,502×': enough digits to tell small gains apart, few for big ones. */
export function formatRatio(ratio: number): string {
  const digits = ratio < 1.1 ? 2 : ratio < 100 ? 1 : 0
  return `${decimals(digits).format(ratio)}×`
}

export function formatMegabytes(bytes: number): string {
  return `${decimals(1).format(bytes / 1024 ** 2)} MB`
}
