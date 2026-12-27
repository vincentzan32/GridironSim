import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DraftPlayer } from './draft'
import { configOf, fetchDraft, openDrafts, parseDraftLink, progressOf, type SleeperDraft, type SleeperPick } from './sleeperDraft'

const d: SleeperDraft = {
  draft_id: '1', season: '2027', status: 'drafting', type: 'snake',
  settings: { teams: 2, rounds: 8, slots_qb: 1, slots_rb: 2, slots_super_flex: 1, slots_lb: 1, slots_bn: 3, reversal_round: 0 },
  slot_to_roster_id: { 1: 7, 2: 9 },
}
const ours = new Map<string, DraftPlayer>(['a', 'b', 'c'].map((x) => [`s-${x}`, { player_id: x, name: x, position: 'RB', team: null, adp: 1, points: 100 }]))
const pick = (pick_no: number, player: string, draft_slot: number, roster_id?: number): SleeperPick => ({ pick_no, player_id: player, draft_slot, roster_id })

describe('following a Sleeper draft', () => {
  it('reads links and ids', () => {
    expect(parseDraftLink(' https://sleeper.com/draft/nfl/1402335383206772736?ftue=x ')).toBe('1402335383206772736')
    expect(parseDraftLink('1402335383206772736')).toBe('1402335383206772736')
    expect(parseDraftLink('https://sleeper.com/leagues/1402335382120476672')).toBeNull()
    expect(parseDraftLink('hello')).toBeNull()
  })
  it('takes over the settings, counting unknown slots as bench', () => {
    expect(configOf(d, 2)).toEqual({ teams: 2, mySlot: 2, slots: { QB: 1, RB: 2, SUPER_FLEX: 1 }, bench: 4 })
  })
  it('says which drafts it cannot follow', () => {
    expect(configOf({ ...d, type: 'auction' }, 1)).toMatch(/auction/)
    expect(configOf({ ...d, type: 'linear' }, 1)).toMatch(/linear/)
    expect(configOf({ ...d, settings: { ...d.settings, reversal_round: 3 } }, 1)).toMatch(/reversal/)
    expect(configOf({ ...d, settings: {} }, 1)).toMatch(/settings/)
  })
  it('puts picks in order and gives traded ones to the team that made them', () => {
    const p = progressOf(d, [pick(2, 's-b', 2, 9), pick(1, 's-a', 1, 9), pick(3, 's-c', 2)], ours)
    expect(p).toEqual({ picks: ['a', 'b', 'c'], owners: [1, 1, 1], kept: [], extra: [] })
  })
  it('keeps future keepers apart until their pick comes up', () => {
    const p = progressOf(d, [pick(1, 's-a', 1, 7), pick(4, 's-c', 1, 7)], ours)
    expect(p.picks).toEqual(['a'])
    expect(p.kept).toEqual([{ id: 'c', team: 0 }])
  })
  it('names players the board does not have', () => {
    const p = progressOf(d, [{ ...pick(1, '99', 1), metadata: { first_name: 'Roquan', last_name: 'Smith', position: 'LB', team: 'BAL' } }], ours)
    expect(p.picks).toEqual(['sleeper-99'])
    expect(p.extra[0]).toMatchObject({ name: 'Roquan Smith', position: 'LB', points: 0 })
  })
})

describe('asking Sleeper', () => {
  afterEach(() => vi.unstubAllGlobals())
  const answer = (status: number, body: unknown) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status })))
  it('knows a missing draft from an outage', async () => {
    answer(404, null)
    expect(await fetchDraft('1')).toBeNull()
    answer(500, null)
    await expect(fetchDraft('1')).rejects.toThrow(/answering/)
  })
  it('lists only drafts that are not over', async () => {
    answer(200, [{ ...d, status: 'complete' }, { ...d, draft_id: '2', status: 'pre_draft' }])
    expect((await openDrafts('u', 2027)).map((x) => x.draft_id)).toEqual(['2'])
  })
})
