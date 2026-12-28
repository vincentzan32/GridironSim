// Runs the draft advice off the main thread, so the page stays responsive while it thinks.
import { advise, type DraftConfig, type DraftPlayer } from './draft'

export interface AdviceRequest {
  id: number
  pool: DraftPlayer[]
  rosters: DraftPlayer[][]
  pick: number
  config: DraftConfig
}

self.onmessage = (e: MessageEvent<AdviceRequest>) => {
  const { id, pool, rosters, pick, config } = e.data
  self.postMessage({ id, advice: advise(pool, rosters, pick, config) })
}
