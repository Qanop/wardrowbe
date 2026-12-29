import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import InspoPage from '@/app/dashboard/inspo/page'
import { MobileSidebar } from '@/components/mobile-sidebar'
import { Sidebar } from '@/components/sidebar'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['inspo', 'constants', 'common', 'errors', 'nav', 'outfits'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

const oxford = {
  id: 'i1', name: 'Oxford', type: 'shirt', primary_color: 'white', wear_count: 0,
  last_worn_at: null, thumbnail_url: null,
}
const GARMENTS = [
  { type: 'shirt', color: 'white', pattern: 'solid', formality: null, fit: null, matches: [oxford] },
  { type: 'boots', color: 'black', pattern: 'striped', formality: null, fit: null, matches: [] },
]
const photo = new File(['x'], 'look.jpg', { type: 'image/jpeg' })

interface Wish { id: string; garment: number; done: boolean }

/** A small stand-in for the server, so that each test sees what a refetch would bring. */
function serve({ aiUi = true, saved = false, read = false, style = null as string | null, readFails = false, wishes = [] as Wish[] } = {}) {
  const state = { saved, read, wishes: [...wishes] }
  const calls: string[] = []
  const base = { id: 'l1', image_url: '/photo.jpg', created_at: '2026-12-01T10:00:00Z', style }
  const look = () => ({
    ...base,
    garments: state.read
      ? GARMENTS.map((g, n) => ({ ...g, on_wishlist: state.wishes.some((w) => w.garment === n) }))
      : null,
  })
  const none = () => new Response(null, { status: 204 })
  const routes: Record<string, (init?: RequestInit) => Response> = {
    'GET /try-on/photo': () => Response.json({ enabled: false, image_url: null }),
    'GET /health/features': () => Response.json({ ai_ui_enabled: aiUi }),
    'GET /inspo/looks': () =>
      Response.json({
        looks: state.saved
          ? [{ ...base, garment_count: state.read ? 2 : null, owned_count: state.read ? 1 : 0 }]
          : [],
      }),
    'POST /inspo/looks': () => {
      state.saved = true
      return Response.json(look(), { status: 201 })
    },
    'GET /inspo/looks/l1': () => Response.json(look()),
    'POST /inspo/looks/l1/read': () => {
      if (readFails) return Response.json({ error_code: 'AI_UNREACHABLE' }, { status: 502 })
      state.read = true
      return Response.json(look())
    },
    'DELETE /inspo/looks/l1': () => {
      state.saved = false
      return none()
    },
    'GET /inspo/wishlist': () =>
      Response.json({
        items: state.wishes.map(({ id, garment, done }) => ({
          ...GARMENTS[garment], id, done, look_id: 'l1',
        })),
      }),
    'POST /inspo/wishlist': (init) => {
      state.wishes.push({ id: 'w1', garment: JSON.parse(String(init?.body)).garment, done: false })
      return none()
    },
    'PATCH /inspo/wishlist/w1': (init) => {
      state.wishes[0].done = JSON.parse(String(init?.body)).done
      return none()
    },
    'DELETE /inspo/wishlist/w1': () => {
      state.wishes = []
      return none()
    },
  }
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const route = `${init?.method ?? 'GET'} ${String(url).replace('/api/v1', '')}`
    calls.push(route)
    if (!routes[route]) throw new Error(`unexpected ${route}`)
    return routes[route](init)
  }) as unknown as typeof fetch
  return calls
}

function show(ui: React.ReactElement = <InspoPage />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <NextIntlClientProvider locale="en" messages={messages} timeZone="UTC">
      <QueryClientProvider client={client}>{ui}</QueryClientProvider>
    </NextIntlClientProvider>,
  )
}

const pick = () => fireEvent.change(screen.getByLabelText('Add a photo'), { target: { files: [photo] } })
const openLook = async () =>
  fireEvent.click(await screen.findByRole('button', { name: /Saved on December 1, 2026/ }))
const openWishlist = () => fireEvent.mouseDown(screen.getByRole('tab', { name: 'Wishlist' }))

beforeEach(() => vi.clearAllMocks())

describe('inspo board', () => {
  it('does not call a similar piece the same one', async () => {
    const [shirt] = GARMENTS
    GARMENTS[0] = { ...shirt, matches: [{ ...oxford, type: 't-shirt' }] }
    try {
      serve({ saved: true, read: true })
      show()
      await openLook()
      expect(await screen.findByText('You already own something similar')).toBeInTheDocument()
      expect(screen.queryByText('You own this')).toBeNull()
    } finally {
      GARMENTS[0] = shirt
    }
  })

  it('saves a photo, reads it and shows owned and missing pieces', async () => {
    const calls = serve()
    show()
    expect(await screen.findByText(/No looks yet/)).toBeInTheDocument()
    pick()

    const dialog = await screen.findByRole('dialog')
    const shirt = (await within(dialog).findByText('Shirt (White)')).closest('li')!
    expect(within(shirt).getByText('You own this')).toBeInTheDocument()
    expect(within(shirt).getByRole('link', { name: 'Oxford' })).toHaveAttribute(
      'href',
      '/dashboard/wardrobe?item=i1',
    )
    expect(within(shirt).queryByRole('button', { name: 'Add to wishlist' })).toBeNull()

    const boots = within(dialog).getByText('Boots (Black, Striped)').closest('li')!
    expect(within(boots).getByText('Not in your wardrobe')).toBeInTheDocument()
    fireEvent.click(within(boots).getByRole('button', { name: 'Add to wishlist' }))
    expect(await within(boots).findByText('On your wishlist')).toBeInTheDocument()
    expect(calls.indexOf('POST /inspo/looks')).toBeLessThan(calls.indexOf('POST /inspo/looks/l1/read'))
  })

  it('keeps the photo when the AI cannot be reached and offers to read it again', async () => {
    const calls = serve({ readFails: true })
    show()
    await screen.findByText(/No looks yet/)
    pick()

    await waitFor(() => expect(calls).toContain('POST /inspo/looks/l1/read'))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Find the pieces' })).toBeEnabled())
    expect(screen.getByRole('img', { name: 'Photo of the look' })).toBeInTheDocument()
  })

  it('still saves photos when AI is off, without the AI action', async () => {
    const calls = serve({ aiUi: false })
    show()
    await screen.findByText(/No looks yet/)
    pick()

    expect(await screen.findByText(/once AI is turned on/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Find the pieces' })).toBeNull()
    expect(calls).not.toContain('POST /inspo/looks/l1/read')
  })

  it('deletes a look only after a confirmation', async () => {
    const calls = serve({ saved: true, read: true })
    show()
    expect(await screen.findByText('You own 1 of 2')).toBeInTheDocument()
    await openLook()
    fireEvent.click(await screen.findByRole('button', { name: 'Delete look' }))
    expect(calls).not.toContain('DELETE /inspo/looks/l1')
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }))

    expect(await screen.findByText(/No looks yet/)).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('wishlist', () => {
  it('ticks a piece off and removes it', async () => {
    serve({ saved: true, read: true, wishes: [{ id: 'w1', garment: 1, done: false }] })
    show()
    openWishlist()
    const box = await screen.findByRole('checkbox', { name: 'Got it: Boots (Black, Striped)' })
    fireEvent.click(box)
    await waitFor(() => expect(box).toBeChecked())

    fireEvent.click(screen.getByRole('button', { name: 'Remove Boots (Black, Striped)' }))
    expect(await screen.findByText(/Nothing here yet/)).toBeInTheDocument()
  })

  it('points out a wanted piece the user owns by now and opens its look', async () => {
    serve({ saved: true, read: true, wishes: [{ id: 'w1', garment: 0, done: false }] })
    show()
    openWishlist()
    expect(await screen.findByText('You now own something like this')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Show the look' }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })
})

describe.each([
  ['sidebar', <Sidebar key="s" />],
  ['mobile sidebar', <MobileSidebar key="m" open onClose={() => {}} />],
])('%s', (_, nav) => {
  it('links to the board even when AI is off', async () => {
    const calls = serve({ aiUi: false })
    show(nav)
    await waitFor(() => expect(calls).toContain('GET /health/features'))
    expect(screen.getByRole('link', { name: 'Inspo' })).toHaveAttribute('href', '/dashboard/inspo')
  })
})

it('names the style of a look that was made in the morning', async () => {
  serve({ saved: true, read: true, style: 'surprise' })
  show()
  const name = messages.inspo.newLooks.styles.surprise
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(name) }))
  expect(await screen.findByRole('dialog', { name })).toBeInTheDocument()
})
