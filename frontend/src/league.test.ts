import { describe, expect, it } from 'vitest'
import { parseLeagueInput, platformName, scoringAdj, scoringLabel } from './league'

describe('connect a league', () => {
  it.each([
    ['sleeper', 'https://sleeper.com/leagues/1402335382120476672/team', { kind: 'league', key: 'sleeper:1402335382120476672' }],
    ['sleeper', ' 1402335382120476672 ', { kind: 'league', key: 'sleeper:1402335382120476672' }],
    ['sleeper', 'some_user', { kind: 'user', username: 'some_user' }],
    ['espn', 'https://fantasy.espn.com/football/league?leagueId=42&x=1', { kind: 'league', key: 'espn:42' }],
    ['espn', '42', { kind: 'league', key: 'espn:42' }],
  ] as const)('%s: %s', (platform, text, want) => {
    expect(parseLeagueInput(platform, text)).toEqual(want)
  })
  it.each([['sleeper', ''], ['sleeper', 'two words'], ['espn', 'my league']] as const)('%s rejects "%s"', (platform, text) => {
    expect(parseLeagueInput(platform, text).kind).toBe('error')
  })
  it('names scoring formats, custom rules included', () => {
    expect([scoringLabel('half'), scoringLabel('ppr~pass_td:2')]).toEqual(['Half PPR', 'Full PPR + custom rules'])
    expect([scoringAdj('std'), scoringAdj('ppr~pass_td:2')]).toEqual(['standard-scoring', 'custom-scoring'])
  })
  it('names platforms', () => {
    expect([platformName('espn'), platformName('new'), platformName(undefined)]).toEqual(['ESPN', 'new', ''])
  })
})
