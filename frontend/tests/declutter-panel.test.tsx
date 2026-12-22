import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DeclutterPanel } from '@/components/style/declutter-panel'

vi.unmock('next-intl')

const messagesFor = (locale: string) =>
  Object.fromEntries(
    ['style', 'constants', 'common', 'errors'].map((ns) => [
      ns,
      JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', locale, `${ns}.json`), 'utf8')),
    ]),
  )

const piece = (id: string, name: string, fields = {}) => ({
  id,
  name,
  type: 'shirt',
  primary_color: 'navy',
  wear_count: 0,
  last_worn_at: null,
  thumbnail_url: null,
  medium_url: null,
  brand: null,
  material: null,
  size: null,
  purchase_price: null,
  cost_per_wear: null,
  added_on: '2026-01-15',
  reason: 'neverWorn',
  group_total: 2,
  ...fields,
})

const LINEN = piece('a', 'Linen shirt', { brand: 'Acme', material: 'linen', size: 'M' })
const COAT = piece('b', 'Old coat', {
  type: 'coat',
  wear_count: 4,
  last_worn_at: '2025-03-02',
  purchase_price: 80,
  cost_per_wear: 20,
  reason: 'dormant',
})

let sent: string[]
let bodies: unknown[]

/** A server whose list loses a piece once it is kept or archived, and regains it on undo. */
function serve(all: ReturnType<typeof piece>[], failing = false) {
  sent = []
  bodies = []
  const gone = new Set<string>()
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url).replace('/api/v1', '')
    const method = init?.method ?? 'GET'
    if (path === '/style/declutter') {
      return Response.json({ keep_days: 365, items: all.filter((i) => !gone.has(i.id)) })
    }
    if (method === 'GET') return Response.json({ currency: 'EUR' })
    sent.push(`${method} ${path}`)
    if (init?.body) bodies.push(JSON.parse(String(init.body)))
    if (failing) return Response.json({ detail: 'no' }, { status: 500 })
    const id = path.split('/').at(-2)!
    if (method === 'DELETE' || path.endsWith('/restore')) gone.delete(id)
    else gone.add(id)
    return path.endsWith('/keep') ? new Response(null, { status: 204 }) : Response.json({})
  }) as unknown as typeof fetch
}

function show(locale = 'en') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <NextIntlClientProvider locale={locale} messages={messagesFor(locale)} timeZone="UTC">
      <QueryClientProvider client={client}>
        <DeclutterPanel />
      </QueryClientProvider>
    </NextIntlClientProvider>,
  )
}

const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const shown = (name: string) => screen.findByRole('heading', { name })

const writeText = vi.fn()
beforeEach(() => {
  writeText.mockReset().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
})

describe('declutter list', () => {
  it('shows one piece with its reason and facts, and says how long a keep lasts', async () => {
    serve([COAT, LINEN])
    show()
    await shown('Old coat')
    expect(screen.queryByRole('heading', { name: 'Linen shirt' })).not.toBeInTheDocument()
    expect(screen.getByText('2 pieces to go through')).toBeInTheDocument()
    expect(screen.getByText('No wear logged for over a year.')).toBeInTheDocument()
    expect(screen.getByText('March 2, 2025')).toBeInTheDocument()
    expect(await screen.findByText('€20.00')).toBeInTheDocument()
    expect(
      screen.getByText('A piece you keep is not listed again for 12 months.'),
    ).toBeInTheDocument()
  })

  it('keeps a piece, moves on and takes it back', async () => {
    serve([LINEN, COAT])
    show()
    await shown('Linen shirt')
    press('Keep')
    await shown('Old coat')
    expect(await screen.findByText('Kept: Linen shirt')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Undo' })).toBeEnabled())
    press('Undo')
    await shown('Linen shirt')
    expect(sent).toEqual(['PUT /style/declutter/a/keep', 'DELETE /style/declutter/a/keep'])
    await waitFor(() => expect(screen.queryByText('Kept: Linen shirt')).not.toBeInTheDocument())
  })

  it('archives a piece to sell and offers a listing made of stored facts', async () => {
    serve([LINEN])
    show()
    await shown('Linen shirt')
    press('Sell')
    expect(await screen.findByText('To sell: Linen shirt')).toBeInTheDocument()
    expect(sent).toEqual(['POST /items/a/archive'])
    expect(bodies).toEqual([{ reason: 'sell' }])
    expect(screen.getByText('You have gone through the list.')).toBeInTheDocument()

    press('Copy text')
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument()
    expect(writeText).toHaveBeenCalledWith('Acme Shirt\nColor: Navy\nMaterial: Linen\nSize: M')

    await waitFor(() => expect(screen.getByRole('button', { name: 'Undo' })).toBeEnabled())
    press('Undo')
    await shown('Linen shirt')
    expect(sent.at(-1)).toBe('POST /items/a/restore')
  })

  it('writes the listing in the language of the app and leaves out what is not stored', async () => {
    serve([piece('c', 'Hemd', { brand: 'Acme' })])
    show('de')
    await shown('Hemd')
    press('Verkaufen')
    fireEvent.click(await screen.findByRole('button', { name: 'Text kopieren' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('Acme Hemd\nFarbe: Marineblau'))
  })

  it('leaves a piece for later without a request and can go through it again', async () => {
    serve([LINEN])
    show()
    await shown('Linen shirt')
    press('Decide later')
    expect(screen.getByText('For later: Linen shirt')).toBeInTheDocument()
    press('Go through the ones for later')
    await shown('Linen shirt')
    expect(sent).toEqual([])
  })

  it('stays on the piece when the decision could not be stored', async () => {
    serve([LINEN, COAT], true)
    show()
    await shown('Linen shirt')
    press('Donate')
    await waitFor(() => expect(sent).toHaveLength(1))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Donate' })).toBeEnabled())
    expect(screen.getByRole('heading', { name: 'Linen shirt' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument()
  })
})
