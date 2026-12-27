import { describe, expect, it } from 'vitest'
import { callTone, certainty, changeTone, fill, ink } from './tones'

describe('tones', () => {
  it('leans over or under only past a toss-up', () => {
    expect([0.76, 0.52, 0.48, 0.24].map(callTone)).toEqual(['over', 'neutral', 'neutral', 'under'])
  })
  it('ignores changes smaller than the noise', () => {
    expect([0.2, 0.05, -0.05, -0.2].map((x) => changeTone(x, 0.1))).toEqual(['over', 'neutral', 'neutral', 'under'])
  })
  it('shows confidence as 30% to 100% strength', () => {
    expect(fill('over', certainty(0.5))).toContain('--over) 30%')
    expect(fill('under', certainty(0))).toContain('--under) 100%')
    expect(fill('over', 7)).toContain('100%')
  })
  it('uses the one grey for neutral text', () => {
    expect(ink('neutral')).toBe('var(--muted)')
  })
})
