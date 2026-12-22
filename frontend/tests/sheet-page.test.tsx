import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SheetPage from '@/app/dashboard/outfits/sheet/page'
import { renderSheet } from '@/lib/outfits/sheet-canvas'
import { loadSheet, saveSheet } from '@/lib/outfits/sheet-storage'
import { addDays, getTodayDateStringInTimezone } from '@/lib/utils'

vi.mock('@/lib/outfits/sheet-canvas', () => ({ renderSheet: vi.fn() }))

const today = getTodayDateStringInTimezone('UTC')
const piece = (id: string, type: string) => ({
  id, type, name: `My ${id}`, thumbnail_url: `/api/v1/images/u/${id}.jpg`, image_url: null, is_archived: false,
})
const jeans = piece('jeans', 'jeans')
const outfit = (id: string, date: string, items: unknown[]) => ({
  id, scheduled_for: date, status: 'pending', source: 'manual', occasion: 'casual', name: `Look ${id}`,
  items, feedback: null, created_at: '2026-01-01T00:00:00Z',
})
const planned = [
  outfit('b', addDays(today, 1), [piece('polo', 'polo'), jeans]),
  outfit('a', today, [piece('shirt', 'shirt'), jeans]),
]

function renderPage({ outfits = planned, itemStatus = 200, ai = false } = {}) {
  const urls: string[] = []
  global.fetch = vi.fn(async (input: string) => {
    const url = String(input)
    urls.push(url)
    if (url.includes('/users/me')) return Response.json({ id: 'me', timezone: 'UTC' })
    if (url.includes('/health/features')) return Response.json({ ai_ui_enabled: ai })
    if (url.includes('/outfits')) {
      // One outfit a page, so that the page has to ask for the rest.
      const page = Number(new URL(url, 'http://x').searchParams.get('page'))
      return Response.json({ outfits: outfits.slice(page - 1, page), total: outfits.length, page, has_more: page < outfits.length })
    }
    if (/\/items\/\w+/.test(url)) {
      if (itemStatus !== 200) return Response.json({ detail: 'no' }, { status: itemStatus })
      return Response.json(piece(url.replace(/.*\/items\//, ''), 'boots'))
    }
    if (url.includes('/items')) return Response.json({ items: [piece('hat', 'hat')], total: 1, page: 1, has_more: false })
    return Response.json({}, { status: 404 })
  }) as unknown as typeof fetch
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SheetPage />
    </QueryClientProvider>,
  )
  return urls
}

const tick = (name: string) => screen.findByRole('checkbox', { name })

describe('cheat sheet and packing list', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.mocked(renderSheet).mockReset()
  })

  it('shows each planned piece once, and the outfits by day', async () => {
    const urls = renderPage()

    const sheet = await screen.findByRole('article')
    expect(within(sheet).getAllByText('My jeans')).toHaveLength(1)
    expect(within(sheet).getAllByText(/^Look/).map((node) => node.textContent)).toEqual(['Look a', 'Look b'])
    expect(screen.getAllByRole('checkbox')).toHaveLength(3)
    expect(urls.find((url) => url.includes('/outfits'))).toContain(`date_to=${addDays(today, 6)}`)
  })

  it('keeps ticks and extra lines after a reload', async () => {
    renderPage()
    fireEvent.click(await tick('My jeans'))
    fireEvent.change(screen.getByLabelText('extra'), { target: { value: ' Charger ' } })
    fireEvent.click(screen.getByRole('button', { name: 'add' }))
    fireEvent.click(await tick('Charger'))

    expect(loadSheet('me', today)).toMatchObject({
      packed: ['jeans'],
      extras: [{ text: 'Charger', packed: true }],
    })

    fireEvent.click(screen.getByRole('button', { name: 'clear' }))
    expect(await tick('My jeans')).not.toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'remove' }))
    expect(loadSheet('me', today)).toMatchObject({ packed: [], extras: [] })
  })

  it('shows pieces picked by hand, without outfits', async () => {
    saveSheet('me', { ...loadSheet('me', today), source: 'pick', picked: ['boots'] })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /My hat/ }))

    const sheet = await screen.findByRole('article')
    expect(await within(sheet).findByText('My hat')).toBeInTheDocument()
    expect(within(sheet).getByText('My boots')).toBeInTheDocument()
    expect(within(sheet).queryByText('outfits')).toBeNull()
    expect(loadSheet('me', today).picked).toEqual(['boots', 'hat'])
  })

  it('leaves out a picked piece that was deleted', async () => {
    saveSheet('me', { ...loadSheet('me', today), source: 'pick', picked: ['boots'] })
    renderPage({ itemStatus: 404 })

    expect(await screen.findByText('emptyPick')).toBeInTheDocument()
  })

  it('offers another try when picked pieces fail to load', async () => {
    saveSheet('me', { ...loadSheet('me', today), source: 'pick', picked: ['boots'] })
    renderPage({ itemStatus: 503 })

    expect(await screen.findByText('loadFailed')).toBeInTheDocument()
  })

  it('keeps the last good days while the new ones do not fit', async () => {
    renderPage()
    await screen.findByRole('article')

    fireEvent.change(screen.getByLabelText('to'), { target: { value: addDays(today, -1) } })

    expect(screen.getByRole('alert')).toHaveTextContent('invalidRange')
    expect(loadSheet('me', today).to).toBe(addDays(today, 6))
  })

  it('links to the plan from an empty sheet when AI is on', async () => {
    renderPage({ outfits: [], ai: true })

    expect(await screen.findByRole('link', { name: 'openPlan' })).toHaveAttribute('href', '/dashboard/plan')
  })

  it('does not link to the hidden plan when AI is off', async () => {
    renderPage({ outfits: [] })

    expect(await screen.findByText('emptyPlan')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'openPlan' })).toBeNull()
    expect(screen.getByRole('button', { name: 'download' })).toBeDisabled()
  })

  it('downloads the sheet under its title', async () => {
    vi.mocked(renderSheet).mockResolvedValue({ png: new Blob(), missingPhotos: 0 })
    URL.createObjectURL = vi.fn(() => 'blob:sheet')
    URL.revokeObjectURL = vi.fn()
    const names: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download)
    })
    renderPage()
    await screen.findByRole('article')

    fireEvent.change(screen.getByLabelText('sheetTitle'), { target: { value: 'Rome 1/2' } })
    fireEvent.click(screen.getByRole('button', { name: 'download' }))

    await waitFor(() => expect(names).toEqual(['Rome 1-2.png']))
    expect(vi.mocked(renderSheet).mock.calls[0][0]).toMatchObject({ title: 'Rome 1/2', outfits: [{ id: 'a' }, { id: 'b' }] })
    click.mockRestore()
  })
})
