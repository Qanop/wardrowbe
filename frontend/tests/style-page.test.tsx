import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ColorsPanel } from '@/components/style/colors-panel'
import { MirrorPanel } from '@/components/style/mirror-panel'
import { ReviewPanel } from '@/components/style/review-panel'
import StylePage from '@/app/dashboard/style/page'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['style', 'constants', 'common', 'errors'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

const item = (id: string, name: string | null, type = 'shoes') => ({
  id,
  name,
  type,
  primary_color: 'black',
  wear_count: 0,
  last_worn_at: null,
  thumbnail_url: null,
})
const group = (...items: ReturnType<typeof item>[]) => ({ total: items.length, items })
const NO_COLORS = { profile: null, best_items: group(), avoid_items: group(), neutral_total: 0 }
const AUTUMN = {
  profile: {
    traits: { undertone: 'warm', depth: 'deep', clarity: 'medium' },
    season: 'deep-autumn',
    runner_up: 'true-autumn',
    palette: ['#4A2C1A', '#3E4A26'],
    best: ['olive'],
    avoid: ['pink'],
  },
  best_items: group(item('i1', 'Moss shirt', 'shirt')),
  avoid_items: group(),
  neutral_total: 2,
}

type Handler = (init?: RequestInit) => unknown
let calls: { route: string; init?: RequestInit }[]

function serve(routes: Record<string, Handler>, aiUi = true) {
  calls = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url).replace('/api/v1', '')
    if (path === '/health/features') return Response.json({ ai_ui_enabled: aiUi })
    const route = `${init?.method ?? 'GET'} ${path}`
    calls.push({ route, init })
    if (!routes[route]) throw new Error(`unexpected ${route}`)
    const body = routes[route](init)
    return body === undefined ? new Response(null, { status: 204 }) : Response.json(body)
  }) as unknown as typeof fetch
}

function show(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <NextIntlClientProvider locale="en" messages={messages} timeZone="UTC">
      <QueryClientProvider client={client}>{ui}</QueryClientProvider>
    </NextIntlClientProvider>,
  )
}

const photo = new File(['x'], 'me.jpg', { type: 'image/jpeg' })

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:photo')
  URL.revokeObjectURL = vi.fn()
})

describe('style page', () => {
  it('opens on the mirror', async () => {
    serve({})
    show(<StylePage />)
    expect(await screen.findByRole('tab', { name: 'Outfit mirror' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  })

  it('keeps the quiz and the wardrobe check when AI is off', async () => {
    serve({ 'GET /style/colors': () => NO_COLORS }, false)
    show(<StylePage />)
    expect(await screen.findByRole('tab', { name: 'My colors' })).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'Outfit mirror' })).not.toBeInTheDocument()
    expect(await screen.findByText('How does your skin look in daylight?')).toBeInTheDocument()
  })
})

describe('outfit mirror', () => {
  it('sends the photo and occasion, then shows findings with swaps', async () => {
    serve({
      'POST /style/mirror': () => ({
        garments: [
          { type: 'suit', color: 'navy' },
          { type: 'sneakers', color: null },
        ],
        findings: [
          { code: 'calmColors', tone: 'works', garments: [], swaps: [] },
          { code: 'tooCasual', tone: 'improve', garments: [1], swaps: [item('s1', 'Oxfords')] },
        ],
        comment: 'Sharp suit.',
      }),
    })
    show(<MirrorPanel />)
    const ask = screen.getByRole('button', { name: 'Check my outfit' })
    expect(ask).toBeDisabled()

    fireEvent.change(screen.getByLabelText(/Choose or take a photo/), {
      target: { files: [photo] },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Formal' }))
    fireEvent.click(ask)

    const finding = (await screen.findByText('Too casual for the occasion')).closest('li')!
    expect(within(finding).getByText('Sneakers')).toBeInTheDocument()
    expect(within(finding).getByRole('link', { name: 'Oxfords' })).toHaveAttribute(
      'href',
      '/dashboard/wardrobe?item=s1',
    )
    expect(screen.getByText('Suit (Navy)')).toBeInTheDocument()
    expect(screen.getByText('Sharp suit.')).toBeInTheDocument()
    const sent = calls[0].init?.body as FormData
    expect(sent.get('occasion')).toBe('formal')
    expect((sent.get('image') as File).name).toBe('me.jpg')
  })
})

describe('my colors', () => {
  it('saves only once every question is answered', async () => {
    let saved = false
    serve({
      'GET /style/colors': () => (saved ? AUTUMN : NO_COLORS),
      'PUT /style/colors': () => {
        saved = true
        return AUTUMN
      },
    })
    show(<ColorsPanel />)
    const submit = await screen.findByRole('button', { name: 'Show my palette' })
    fireEvent.click(screen.getByRole('radio', { name: /Warm/ }))
    fireEvent.click(screen.getByRole('radio', { name: /Deep/ }))
    expect(submit).toBeDisabled()
    fireEvent.click(screen.getByRole('radio', { name: /Some contrast/ }))
    fireEvent.click(submit)

    expect(await screen.findByRole('heading', { name: 'Deep Autumn' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Moss shirt' })).toBeInTheDocument()
    const put = calls.find((c) => c.route === 'PUT /style/colors')
    expect(JSON.parse(String(put?.init?.body))).toEqual(AUTUMN.profile.traits)
  })
})

describe('wardrobe check', () => {
  it('words each gap and lists what is not worn', async () => {
    serve({
      'GET /style/wardrobe-review': () => ({
        item_count: 9,
        enough_items: true,
        enough_wear_logged: true,
        gaps: [
          {
            code: 'occasion',
            severity: 'medium',
            regions: ['lower', 'feet'],
            occasion: 'formal',
            season: null,
          },
        ],
        retire: [{ code: 'neverWorn', ...group(item('n1', null, 'hat')) }],
        missing_colors: ['olive'],
      }),
    })
    show(<ReviewPanel />)
    expect(
      await screen.findByText('Formal: nothing suitable among your bottoms and shoes.'),
    ).toBeInTheDocument()
    expect(screen.getByText('1 piece added over 3 months ago and never worn')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Hat' })).toBeInTheDocument()
    expect(screen.getByText('Olive')).toBeInTheDocument()
  })

  it('does not claim that everything is worn when few wears are logged', async () => {
    serve({
      'GET /style/wardrobe-review': () => ({
        item_count: 9,
        enough_items: true,
        enough_wear_logged: false,
        gaps: [],
        retire: [],
        missing_colors: [],
      }),
    })
    show(<ReviewPanel />)
    expect(await screen.findByText(/^Log what you wear on a few more days/)).toBeInTheDocument()
    expect(screen.queryByText(/You wear what you own/)).not.toBeInTheDocument()
  })

  it('asks for more items instead of reporting everything as missing', async () => {
    serve({
      'GET /style/wardrobe-review': () => ({
        item_count: 2,
        enough_items: false,
        enough_wear_logged: false,
        gaps: [],
        retire: [],
        missing_colors: [],
      }),
    })
    show(<ReviewPanel />)
    expect(await screen.findByText('Add at least 5 items to get a check.')).toBeInTheDocument()
  })
})
