import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { PutAwayButton, PutAwayNotice } from '@/components/item-put-away'
import type { Item } from '@/lib/types'

const item = { id: 'i1', name: 'Coat', type: 'coat', updated_at: '2026-12-01T00:00:00Z' } as Item

function show(ui: React.ReactElement) {
  const calls: string[] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push(`${init?.method} ${String(url).replace('/api/v1', '')}`)
    return Response.json(item)
  }) as unknown as typeof fetch
  render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
  return calls
}

describe('putting a piece away', () => {
  it('archives it and closes the window', async () => {
    const onDone = vi.fn()
    const calls = show(<PutAwayButton item={item} onDone={onDone} />)
    fireEvent.click(screen.getByRole('button', { name: 'action' }))

    await waitFor(() => expect(onDone).toHaveBeenCalled())
    expect(calls).toContain('POST /items/i1/archive')
  })

  it('says why it was put away and brings it back', async () => {
    const away = { ...item, is_archived: true, archived_at: '2026-12-05T00:00:00Z', archive_reason: 'sell' }
    const calls = show(<PutAwayNotice item={away} />)
    expect(screen.getByText(/\(sell\)/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'restore' }))

    await waitFor(() => expect(calls).toContain('POST /items/i1/restore'))
  })
})
