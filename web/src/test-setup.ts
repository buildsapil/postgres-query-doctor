import '@testing-library/jest-dom/vitest'

// jsdom has no matchMedia; the SQL editor uses it to follow the system's dark mode.
window.matchMedia ??= (query: string) =>
  ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }) as unknown as MediaQueryList
