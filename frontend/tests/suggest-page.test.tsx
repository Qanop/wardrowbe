import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SuggestPage from '@/app/dashboard/suggest/page'

const params = vi.hoisted(() => ({ current: new URLSearchParams() }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => '/dashboard/suggest',
  useSearchParams: () => params.current,
}))

beforeEach(() => window.sessionStorage.clear())

it('sends the note with the request, and leaves it out when blank', async () => {
  const bodies: { note?: string }[] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/outfits/suggest-options')) {
      bodies.push(JSON.parse(String(init?.body)))
      return Response.json([])
    }
    if (String(url).endsWith('/preferences')) return Response.json({ default_occasion: 'casual' })
    return Response.json({}, { status: 404 })
  }) as unknown as typeof fetch

  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SuggestPage />
    </QueryClientProvider>,
  )
  const submit = await screen.findByRole('button', { name: /getSuggestion/i })
  await waitFor(() => expect(submit).toBeEnabled())
  const note = screen.getByLabelText(/note\.label/)

  fireEvent.change(note, { target: { value: '  Long walk ' } })
  fireEvent.click(submit)
  await waitFor(() => expect(bodies).toHaveLength(1))
  await waitFor(() => expect(submit).toBeEnabled())
  fireEvent.change(note, { target: { value: '   ' } })
  fireEvent.click(submit)
  await waitFor(() => expect(bodies).toHaveLength(2))

  expect(bodies.map((body) => body.note)).toEqual(['Long walk', undefined])
})

it('sends what was wrong with a dismissed option and moves on to the next one', async () => {
  const option = (id: string, name: string) => ({
    id,
    occasion: 'casual',
    status: 'pending',
    source: 'on_demand',
    items: [{ id: `${id}-tee`, type: 'shirt', name, thumbnail_url: null, colors: [], position: 0 }],
  })
  const rejected: [string, unknown][] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url)
    if (path.endsWith('/outfits/suggest-options')) {
      return Response.json([option('o1', 'First tee'), option('o2', 'Second tee')])
    }
    if (path.endsWith('/reject')) {
      rejected.push([path, JSON.parse(String(init?.body))])
      return Response.json({})
    }
    if (path.endsWith('/preferences')) return Response.json({ default_occasion: 'casual' })
    return Response.json({}, { status: 404 })
  }) as unknown as typeof fetch

  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SuggestPage />
    </QueryClientProvider>,
  )
  const submit = await screen.findByRole('button', { name: /getSuggestion/i })
  await waitFor(() => expect(submit).toBeEnabled())
  fireEvent.click(submit)

  fireEvent.click((await screen.findAllByRole('button', { name: /dismissOutfit/ }))[0])
  const dialog = within(await screen.findByRole('dialog'))
  expect(rejected).toEqual([])
  fireEvent.click(dialog.getByRole('button', { name: 'First tee' }))
  fireEvent.click(dialog.getByRole('button', { name: /confirm/ }))

  await waitFor(() => expect(rejected).toHaveLength(1))
  expect(rejected[0][0]).toMatch(/\/outfits\/o1\/reject$/)
  expect(rejected[0][1]).toEqual({ item_ids: ['o1-tee'] })
  await waitFor(() => expect(screen.queryByText('First tee')).toBeNull())
  expect(screen.getAllByText('Second tee').length).toBeGreaterThan(0)
})

describe('outfits that wait for an answer', () => {
  const waiting = (id: string, occasion: string) => ({
    id,
    occasion,
    status: 'pending',
    source: 'scheduled',
    morning: true,
    reasoning: `Look ${id}`,
    items: [],
  })
  const never = new Promise<Response>(() => {})
  let made: Response | Promise<Response>
  let posts: string[]

  beforeEach(() => {
    window.sessionStorage.clear()
    params.current = new URLSearchParams()
    made = never
    posts = []
    let ready = [waiting('c1', 'casual'), waiting('c2', 'casual'), waiting('o1', 'office')]
    global.fetch = vi.fn(async (input: string, init?: RequestInit) => {
      const path = String(input)
      if (init?.method === 'POST') {
        posts.push(path.replace(/.*\/outfits/, ''))
        if (path.endsWith('/suggest-options')) {
          const response = await made
          const fresh = await response.clone().json()
          if (response.ok) ready = [...ready, ...fresh]
          return response
        }
        const [, id] = path.match(/outfits\/(\w+)\//) ?? []
        ready = ready.filter((outfit) => outfit.id !== id)
        return Response.json({})
      }
      if (path.endsWith('/suggestions/today')) return Response.json(ready)
      if (path.endsWith('/preferences')) return Response.json({ default_occasion: 'office' })
      if (path.endsWith('/try-on/photo')) return Response.json({ enabled: true, image_url: '/me.jpg' })
      if (path.includes('/try-on/outfits/')) {
        return Response.json({ status: 'ready', image_url: '/on-me.jpg', error_code: null })
      }
      return Response.json({}, { status: 404 })
    }) as unknown as typeof fetch
  })

  function open() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const page = (
      <QueryClientProvider client={client}>
        <SuggestPage />
      </QueryClientProvider>
    )
    let view = render(page)
    return () => {
      view.unmount()
      view = render(page)
    }
  }

  it('shows those of the default occasion with their pictures, and the others at a click', async () => {
    const comeBack = open()
    expect(await screen.findByText('Look o1')).toBeVisible()
    expect(await screen.findByRole('img', { name: /pictureAlt/ })).toBeVisible()

    fireEvent.click(screen.getByRole('button', { name: 'casual' }))
    expect(await screen.findByText('Look c1')).toBeVisible()

    comeBack()
    expect(await screen.findByText('Look c1')).toBeVisible()
    expect(posts).toEqual([])
  })

  it('keeps them when starting over, and offers them in the form', async () => {
    const comeBack = open()
    fireEvent.click(await screen.findByRole('button', { name: 'startOver' }))
    expect(await screen.findByRole('button', { name: /getSuggestion/ })).toBeEnabled()

    comeBack()
    fireEvent.click(await screen.findByRole('button', { name: /office/ }))
    fireEvent.click(screen.getByRole('button', { name: 'showReady' }))
    expect(await screen.findByText('Look o1')).toBeVisible()
    expect(posts).toEqual([])
  })

  it('goes on making new ones after leaving, which then replace the old ones', async () => {
    let answer = (_: Response) => {}
    made = new Promise((resolve) => {
      answer = resolve
    })
    const comeBack = open()
    fireEvent.click(await screen.findByRole('button', { name: 'casual' }))
    fireEvent.click(await screen.findByRole('button', { name: /generateNew/ }))
    await waitFor(() => expect(posts).toEqual(['/suggest-options']))

    comeBack()
    expect(await screen.findByRole('button', { name: 'generating' })).toBeDisabled()
    answer(Response.json([waiting('new', 'casual')]))
    expect(await screen.findByText('Look new')).toBeVisible()
    await waitFor(() => expect(posts.slice(1)).toEqual(['/c1/skip', '/c2/skip']))
  })

  it('keeps the old ones when making new ones fails', async () => {
    made = Response.json({ detail: 'no' }, { status: 503 })
    open()
    fireEvent.click(await screen.findByRole('button', { name: /tryAnother/ }))
    expect(await screen.findByRole('alert')).toBeVisible()
    expect(await screen.findByText('Look o1')).toBeVisible()
    expect(posts).toEqual(['/suggest-options'])
  })

  it('skips the other ones of the occasion once one is chosen', async () => {
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'casual' }))
    fireEvent.click(await screen.findByRole('button', { name: 'loveIt' }))
    expect(await screen.findByRole('button', { name: /getSuggestion/ })).toBeVisible()
    expect(posts).toEqual(['/c1/accept', '/c2/skip'])
  })

  it('opens the form for someone who comes with an item', async () => {
    params.current = new URLSearchParams({ item: 'i1' })
    open()
    expect(await screen.findByRole('button', { name: /getSuggestion/ })).toBeVisible()
    expect(screen.queryByText('Look o1')).toBeNull()
  })
})
