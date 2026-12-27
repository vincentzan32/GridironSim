/** Colors for predictions. Over/under never stand alone: pair them with `arrow` or a sign. */
export type Tone = 'over' | 'under' | 'neutral'

const TOSS_UP = 0.55 // a favorite below this is a coin flip

/** Which way a win chance leans. */
export const callTone = (p: number): Tone => (p >= TOSS_UP ? 'over' : p <= 1 - TOSS_UP ? 'under' : 'neutral')
/** Which way a change goes; anything smaller than `noise` is neutral. */
export const changeTone = (x: number, noise = 0): Tone => (x > noise ? 'over' : x < -noise ? 'under' : 'neutral')

export const ARROW: Record<Tone, string> = { over: '▲', under: '▼', neutral: '' }
/** Text color for a tone. Neutral text uses the one grey. */
export const ink = (t: Tone) => (t === 'neutral' ? 'var(--muted)' : `var(--${t})`)

/** A fill whose strength shows confidence: 30% at none, 100% when certain. Mixed with the card
 *  rather than see-through, so marks that overlap don't add up to a third shade. */
export const fill = (t: Tone, confidence = 1) =>
  `color-mix(in srgb, var(--${t}) ${Math.round(30 + 70 * Math.max(0, Math.min(1, confidence)))}%, var(--surface))`
/** How sure a win chance is: 0 for a coin flip, 1 for a certainty. */
export const certainty = (p: number) => Math.abs(p - 0.5) * 2
