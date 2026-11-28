import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import './index.css'
import type { ReplayData } from './types'

async function start() {
  // `VITE_REPLAY=1 pnpm build` makes the static replay demo, which needs no API.
  const replay =
    import.meta.env.VITE_REPLAY === '1'
      ? ((await import('./replay-data.json')).default as ReplayData)
      : undefined
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App replay={replay} />
    </StrictMode>,
  )
}

void start()
