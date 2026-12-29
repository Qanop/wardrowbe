import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import PlanPage from '@/app/dashboard/plan/page'
import { outfitsByDay } from '@/lib/outfits/plan'
import type { Outfit } from '@/lib/types'
import { addDays, getTodayDateStringInTimezone } from '@/lib/utils'

const today = getTodayDateStringInTimezone('UTC')
const day = (n: number) => addDays(today, n)

function outfit(id: string, date: string, change: Partial<Outfit> = {}) {
  return {
    id,
    scheduled_for: date,
    status: 'pending',
    source: 'on_demand',
    occasion: 'casual',
    name: `Look ${id}`,
    items: [],
    feedback: null,
    created_at: '2026-01-01T00:00:00Z',
    ...change,
  } as unknown as Outfit
}

function renderPage({ planned = [] as Outfit[], forecastError = '', failOn = '' } = {}) {
  const posts: { path: string; body: Record<string, string> }[] = []
  const outfits = [...planned]
  global.fetch = vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input)
    if (init?.method === 'POST') {
      const body = init.body ? JSON.parse(String(init.body)) : {}
      posts.push({ path: url.replace(/.*\/outfits/, ''), body })
      if (body.date === failOn) return Response.json({ error_code: 'AI_SERVICE_UNAVAILABLE' }, { status: 503 })
      const made = outfit(`new-${posts.length}`, body.date)
      outfits.push(made)
      return Response.json(made)
    }
    if (url.includes('/weather/forecast')) {
      if (forecastError) return Response.json({ error_code: forecastError }, { status: 400 })
      return Response.json({
        forecast: [0, 1, 2].map((n) => ({
          date: day(n), temp_min: n, temp_max: n + 10, precipitation_chance: 20,
          condition: 'cloudy', condition_code: 3,
        })),
      })
    }
    if (url.includes('/preferences')) return Response.json({ default_occasion: 'office' })
    if (url.includes('/users/me')) return Response.json({ timezone: 'UTC' })
    if (url.includes('/outfits')) return Response.json({ outfits, total: outfits.length })
    return Response.json({}, { status: 404 })
  }) as unknown as typeof fetch
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PlanPage />
    </QueryClientProvider>,
  )
  return posts
}

describe('week plan', () => {
  it('plans only the empty days, one after another', async () => {
    const posts = renderPage({ planned: [outfit('a', day(1))] })

    fireEvent.click(await screen.findByRole('button', { name: /planAll/ }))

    await waitFor(() => expect(screen.queryByText(/^(plan\.)?empty$/)).toBeNull())
    expect(posts).toEqual([
      { path: '/plan-day', body: { date: day(0), occasion: 'office' } },
      { path: '/plan-day', body: { date: day(2), occasion: 'office' } },
    ])
  })

  it('plans the week again, but not today', async () => {
    const posts = renderPage({
      planned: [outfit('a', day(0)), outfit('b', day(1)), outfit('c', day(2))],
    })

    fireEvent.click(await screen.findByRole('button', { name: /planAgain/ }))

    await waitFor(() => expect(posts.map(({ body }) => body)).toEqual([
      { date: day(1), occasion: 'casual', replaces: 'b' },
      { date: day(2), occasion: 'casual', replaces: 'c' },
    ]))
  })

  it.each([{ status: 'accepted' }, { source: 'manual' }] as Partial<Outfit>[])(
    'does not offer to change %o', async (change) => {
      renderPage({ planned: [outfit('b', day(1)), outfit('c', day(2), change)] })
      await screen.findByText('Look c')
      expect(screen.queryByRole('button', { name: /planAgain/ })).toBeNull()
    })

  it('stops at the first day that fails', async () => {
    const posts = renderPage({ failOn: day(0) })

    fireEvent.click(await screen.findByRole('button', { name: /planAll/ }))

    await waitFor(() => expect(posts).toHaveLength(1))
    await waitFor(() => expect(screen.getByRole('button', { name: /planAll/ })).toBeEnabled())
    expect(posts).toHaveLength(1)
  })

  it('replaces or removes the outfit of a day', async () => {
    const posts = renderPage({ planned: [outfit('a', day(1))] })

    fireEvent.click(await screen.findByRole('button', { name: /another/ }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toEqual({ date: day(1), occasion: 'casual', replaces: 'a' })

    const remove = screen.getByRole('button', { name: /remove/ })
    await waitFor(() => expect(remove).toBeEnabled())
    fireEvent.click(remove)
    await waitFor(() => expect(posts[1]?.path).toMatch(/\/skip$/))
  })

  it('clears a day that has several suggestions', async () => {
    const posts = renderPage({ planned: [outfit('a', day(1)), outfit('b', day(1))] })

    fireEvent.click(await screen.findByRole('button', { name: /remove/ }))

    await waitFor(() => expect(posts.map(({ path }) => path)).toEqual(['/a/skip', '/b/skip']))
  })

  it('leaves a worn outfit alone', async () => {
    renderPage({
      planned: [outfit('a', day(0), { feedback: { worn_at: day(0) } as Outfit['feedback'] })],
    })

    const card = (await screen.findByText('Look a')).closest('.p-4') as HTMLElement
    expect(within(card).queryAllByRole('button')).toEqual([])
  })

  it('shows the user in a planned outfit', async () => {
    renderPage({ planned: [outfit('a', day(1))] })
    const answer = global.fetch
    let status = 'none'
    global.fetch = vi.fn(async (input: string, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/try-on/photo')) return Response.json({ enabled: true, image_url: '/me.jpg' })
      if (url.endsWith('/try-on/outfits/a')) {
        if (init?.method === 'POST') status = 'working'
        return Response.json({ status, image_url: null, error_code: null })
      }
      return answer(input, init)
    }) as unknown as typeof fetch

    fireEvent.click(await screen.findByRole('button', { name: /^title: / }))
    expect(await screen.findByText('working')).toBeVisible()
  })

  describe('one piece of a planned outfit', () => {
    const piece = (id: string, type: string) => ({ id, type, name: id, thumbnail_url: null })
    const look = { items: [piece('tee', 't-shirt'), piece('shorts', 'shorts')] } as Partial<Outfit>

    async function open(options: object[], change: Partial<Outfit> = look) {
      renderPage({ planned: [outfit('a', day(1), change)] })
      const answer = global.fetch
      const puts: { path: string; body: object }[] = []
      const asked = vi.fn()
      global.fetch = vi.fn(async (input: string, init?: RequestInit) => {
        const url = String(input)
        if (url.endsWith('/options')) {
          asked()
          return Response.json(options)
        }
        if (init?.method === 'PUT') {
          puts.push({ path: url.replace(/.*\/outfits/, ''), body: JSON.parse(String(init.body)) })
          return Response.json(outfit('a', day(1), look))
        }
        return answer(input, init)
      }) as unknown as typeof fetch
      fireEvent.click(await screen.findByRole('button', { name: change.items!.at(-1)!.name! }))
      return { puts, asked, dialog: within(await screen.findByRole('dialog')) }
    }

    it('is swapped for the one the user picks', async () => {
      const { puts, asked, dialog } = await open([
        { ...piece('chinos', 'pants'), planned: false },
        { ...piece('jeans', 'jeans'), planned: true },
      ])
      expect(within(await dialog.findByRole('list', { name: /planned/ })).getByText('jeans')).toBeVisible()
      fireEvent.click(dialog.getByRole('button', { name: 'chinos' }))
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
      expect(puts).toEqual([{ path: '/a/items/shorts', body: { replace_with: 'chinos' } }])
      // Asking about the piece that is gone would end in an error message.
      expect(asked).toHaveBeenCalledTimes(1)
    })

    it('is picked for them, from what no other day needs', async () => {
      const { puts, dialog } = await open([
        { ...piece('chinos', 'pants'), planned: false },
        { ...piece('jeans', 'jeans'), planned: true },
      ])
      await dialog.findByRole('button', { name: 'chinos' })
      fireEvent.click(dialog.getByRole('button', { name: /pick/ }))
      await waitFor(() => expect(puts.map(({ body }) => body)).toEqual([{ replace_with: 'chinos' }]))
    })

    it('is taken out', async () => {
      const { puts, dialog } = await open([])
      expect(await dialog.findByText(/none/)).toBeVisible()
      expect(dialog.getByRole('button', { name: /pick/ })).toBeDisabled()
      fireEvent.click(dialog.getByRole('button', { name: /takeOut/ }))
      await waitFor(() => expect(puts.map(({ body }) => body)).toEqual([{ replace_with: null }]))
    })

    it('stays when it is the only one', async () => {
      const { dialog } = await open([], { items: [piece('tee', 't-shirt')] } as Partial<Outfit>)
      expect(dialog.queryByRole('button', { name: /takeOut/ })).toBeNull()
    })
  })

  it('asks for a location when there is none', async () => {
    renderPage({ forecastError: 'LOCATION_NOT_SET' })

    expect(await screen.findByRole('link', { name: /setLocation/ })).toHaveAttribute(
      'href',
      '/dashboard/settings',
    )
  })
})

it('shows a worn outfit before an accepted one before the newest, and no dropped ones', () => {
  const newest = { created_at: '2026-02-01T00:00:00Z' }
  const shown = outfitsByDay([
    outfit('old', day(0)),
    outfit('new', day(0), newest),
    outfit('skipped', day(0), { status: 'skipped', created_at: '2026-03-01T00:00:00Z' }),
    outfit('accepted', day(1), { status: 'accepted' }),
    outfit('newer', day(1), newest),
    outfit('worn', day(2), { feedback: { worn_at: day(2) } as Outfit['feedback'] }),
    outfit('later', day(2), { status: 'accepted', ...newest }),
    outfit('rejected', day(3), { status: 'rejected' }),
    outfit('waiting', day(4), { morning: true }),
    outfit('chosen', day(5), { morning: true, status: 'accepted' }),
  ])

  expect(Object.fromEntries(Array.from(shown).map(([date, [{ id }]]) => [date, id]))).toEqual({
    [day(0)]: 'new',
    [day(1)]: 'accepted',
    [day(2)]: 'worn',
    [day(5)]: 'chosen',
  })
})
