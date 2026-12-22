import { beforeEach, describe, expect, it } from 'vitest'
import { groupByRole, isSheetRange, plannedOutfits, uniqueItems, type SheetContent } from '@/lib/outfits/sheet'
import { SHEET_WIDTH, exportScale, layoutSheet, wrapText } from '@/lib/outfits/sheet-canvas'
import { loadSheet, saveSheet } from '@/lib/outfits/sheet-storage'
import type { Outfit } from '@/lib/types'

const item = (id: string, type: string) => ({ id, type })
const outfit = (id: string, date: string, items = [item('x', 'shirt')], change: Partial<Outfit> = {}) =>
  ({ id, scheduled_for: date, status: 'pending', items, created_at: '2026-01-01', ...change }) as unknown as Outfit

describe('pieces of the sheet', () => {
  it('takes the outfit the plan shows for each day, in day order', () => {
    const planned = plannedOutfits([
      outfit('later', '2026-01-03'),
      outfit('suggested', '2026-01-02'),
      outfit('accepted', '2026-01-02', undefined, { status: 'accepted' }),
      outfit('skipped', '2026-01-01', undefined, { status: 'skipped' }),
      outfit('emptied', '2026-01-04', []),
    ])

    expect(planned.map(({ id }) => id)).toEqual(['accepted', 'later'])
  })

  it('lists a piece once, however many outfits use it', () => {
    expect(uniqueItems([item('a', 'jeans'), item('b', 'shirt'), item('a', 'jeans')]).map(({ id }) => id)).toEqual(['a', 'b'])
  })

  it('groups by role in wearing order, unknown types last', () => {
    const groups = groupByRole([
      item('mystery', 'cape'),
      item('boots', 'boots'),
      item('jeans', 'jeans'),
      item('shirt', 'shirt'),
      item('jeans', 'jeans'),
      item('polo', 'polo'),
    ])

    expect(groups.map(({ role, items }) => [role, items.map(({ id }) => id)])).toEqual([
      ['base_top', ['shirt', 'polo']],
      ['bottom', ['jeans']],
      ['footwear', ['boots']],
      [null, ['mystery']],
    ])
  })

  it('accepts up to 31 days, in order', () => {
    expect(isSheetRange('2026-01-01', '2026-01-01')).toBe(true)
    expect(isSheetRange('2026-01-01', '2026-01-31')).toBe(true)
    expect(isSheetRange('2026-01-01', '2026-02-01')).toBe(false)
    expect(isSheetRange('2026-01-02', '2026-01-01')).toBe(false)
    expect(isSheetRange('', '2026-01-01')).toBe(false)
  })
})

describe('saved sheet', () => {
  beforeEach(() => localStorage.clear())

  const trip = {
    ...loadSheet('me', '2026-01-01'),
    title: 'Rome',
    packed: ['a'],
    extras: [{ text: 'Charger', packed: true }],
  }

  it('is kept per user', () => {
    saveSheet('me', trip)

    expect(loadSheet('me', '2026-01-03')).toEqual(trip)
    expect(loadSheet('other', '2026-01-03')).toMatchObject({ title: '', packed: [], extras: [] })
  })

  it('starts the next trip unpacked but keeps the extra lines', () => {
    saveSheet('me', trip)

    expect(loadSheet('me', '2026-02-01')).toMatchObject({
      from: '2026-02-01',
      to: '2026-02-07',
      title: '',
      packed: [],
      extras: [{ text: 'Charger', packed: false }],
    })
  })

  it('does not reset pieces picked by hand when its days are over', () => {
    saveSheet('me', { ...trip, source: 'pick', picked: ['a'] })

    expect(loadSheet('me', '2026-02-01')).toMatchObject({ from: '2026-02-01', title: 'Rome', packed: ['a'], picked: ['a'] })
  })

  it('starts fresh when the saved value is broken', () => {
    localStorage.setItem('cheat_sheet_v1:me', '{oops')

    expect(loadSheet('me', '2026-01-01').from).toBe('2026-01-01')
  })
})

describe('picture', () => {
  const width = (text: string) => Array.from(text).length

  it('wraps at spaces, between characters without them, and cuts the last line', () => {
    expect(wrapText('navy wool coat', 9, 2, width)).toEqual(['navy wool', 'coat'])
    expect(wrapText('紺色のウールコート', 5, 2, width)).toEqual(['紺色のウー', 'ルコート'])
    expect(wrapText('a very long name for a coat', 8, 2, width)).toEqual(['a very', 'long...'])
    expect(wrapText('  ', 8, 2, width)).toEqual([])
  })

  it('places every photo inside the picture without overlap', () => {
    const pieces = (prefix: string, count: number) =>
      Array.from({ length: count }, (_, i) => ({ id: `${prefix}${i}`, name: `${prefix} ${i} with a longer name`, photo: null }))
    const content: SheetContent = {
      title: 'Rome',
      description: 'Four days',
      groups: [
        { label: 'Tops', pieces: pieces('top', 7) },
        { label: 'Bottoms', pieces: pieces('bottom', 2) },
        { label: 'Shoes', pieces: pieces('shoe', 3) },
        { label: 'Other', pieces: pieces('other', 1) },
      ],
      outfitsLabel: 'Outfits',
      outfits: [1, 2, 3].map((n) => ({ id: `${n}`, day: `Day ${n}`, title: 'Look', pieces: pieces(`look${n}-`, 6) })),
    }

    const { marks, height } = layoutSheet(content, (text, { size }) => text.length * size * 0.55)
    const photos = marks.flatMap((mark) => (mark.kind === 'photo' ? [mark] : []))

    expect(photos).toHaveLength(13 + 18)
    for (const a of photos) {
      expect(a.x).toBeGreaterThanOrEqual(0)
      expect(a.x + a.size).toBeLessThanOrEqual(SHEET_WIDTH)
      expect(a.y + a.size).toBeLessThanOrEqual(height)
      const overlapping = photos.filter(
        (b) => b !== a && a.x < b.x + b.size && b.x < a.x + a.size && a.y < b.y + b.size && b.y < a.y + a.size,
      )
      expect(overlapping).toEqual([])
    }
  })

  it('is twice the size unless a browser could not draw it', () => {
    expect(exportScale(1200, 1500)).toBe(2)
    const scale = exportScale(1200, 9000)
    expect(1200 * 9000 * scale * scale).toBeLessThanOrEqual(16_000_001)
  })
})
