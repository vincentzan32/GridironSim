const SLOT_LABEL: Record<string, string> = { WRRB_FLEX: 'RB/WR', REC_FLEX: 'WR/TE', FLEX: 'Flex', SUPER_FLEX: 'Superflex' }
export const slotLabel = (s: string) => SLOT_LABEL[s] ?? s
