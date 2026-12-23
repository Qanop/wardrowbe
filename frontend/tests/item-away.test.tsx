import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { AwayButton, AwayNotice, isAway } from '@/components/item-away'
import type { Item } from '@/lib/types'

const item = { id: 'i1', name: 'Coat', type: 'coat' } as Item

function show(ui: React.ReactElement) {
  const calls: { call: string; body: unknown }[] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({
      call: `${init?.method} ${String(url).replace('/api/v1', '')}`,
      body: init?.body ? JSON.parse(String(init.body)) : undefined,
    })
    return Response.json(item)
  }) as unknown as typeof fetch
  render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
  return calls
}

describe('a piece that cannot be worn right now', () => {
  it('is away until the day it is back', () => {
    const lent = { ...item, away_reason: 'lent' as const }
    expect(isAway(item, '2026-12-23')).toBe(false)
    expect(isAway(lent, '2026-12-23')).toBe(true)
    expect(isAway({ ...lent, away_until: '2026-12-24' }, '2026-12-23')).toBe(true)
    expect(isAway({ ...lent, away_until: '2026-12-23' }, '2026-12-23')).toBe(false)
  })

  it('is marked with a reason and the day it is back', async () => {
    const calls = show(<AwayButton item={item} today="2026-12-31" />)
    fireEvent.click(screen.getByRole('button', { name: 'action' }))
    const until = screen.getByLabelText('until')
    expect(until).toHaveAttribute('min', '2027-01-01')
    fireEvent.change(until, { target: { value: '2027-01-05' } })
    fireEvent.click(screen.getByRole('button', { name: 'save' }))

    await waitFor(() =>
      expect(calls).toContainEqual({
        call: 'PUT /items/i1/away',
        body: { reason: 'lent', until: '2027-01-05' },
      })
    )
  })

  it('comes back with one click', async () => {
    const calls = show(<AwayNotice item={{ ...item, away_reason: 'repair' }} />)
    fireEvent.click(screen.getByRole('button', { name: 'back' }))
    await waitFor(() => expect(calls.map((c) => c.call)).toContain('DELETE /items/i1/away'))
  })
})
