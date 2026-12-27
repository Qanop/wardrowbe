import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { NewLooksCard, NewLooksPanel } from '@/components/inspo/new-looks'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['outfits', 'errors', 'inspo', 'constants'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

const look = (id: string, style: string, more = {}) => ({
  id,
  style,
  day: '2026-12-23',
  liked: false,
  status: 'ready',
  image_url: `/${id}.jpg`,
  error_code: null,
  pieces: [
    { type: 'sweater', subtype: 'turtleneck', color: 'cream', pattern: 'solid' },
    { type: 'boots', subtype: null, color: 'black', pattern: 'solid' },
  ],
  ...more,
})

function show({ enabled = true, photo = true, today = [] as object[], liked = [] as object[], panel = false } = {}) {
  const state = { daily: false, today, liked }
  const calls: string[] = []
  const bodies: unknown[] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const call = `${init?.method ?? 'GET'} ${String(url).replace('/api/v1', '')}`
    calls.push(call)
    if (init?.body) bodies.push(JSON.parse(String(init.body)))
    switch (call) {
      case 'GET /try-on/photo':
        return Response.json({ enabled, image_url: photo ? '/me.jpg' : null })
      case 'POST /new-looks':
        state.today = [look('n1', 'rock', { status: 'working', image_url: null })]
        return Response.json(state, { status: 202 })
      case 'GET /new-looks':
        return Response.json(state)
      case 'PUT /new-looks/daily':
        state.daily = true
        return new Response(null, { status: 204 })
      default:
        return new Response(null, { status: 204 })
    }
  }) as unknown as typeof fetch
  const view = render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={new QueryClient()}>
        {panel ? <NewLooksPanel /> : <NewLooksCard />}
      </QueryClientProvider>
    </NextIntlClientProvider>,
  )
  return { calls, bodies, view }
}

const button = (name: string) => screen.findByRole('button', { name })

afterEach(() => vi.unstubAllGlobals())

describe('new looks', () => {
  it('have a name for every style of the backend', () => {
    const source = readFileSync(
      resolve(__dirname, '../../backend/app/services/new_looks.py'), 'utf8',
    )
    const styles = Array.from(source.matchAll(/^ {4}"(\w+)": _style\(/gm), (match) => match[1])
    expect(styles.length).toBeGreaterThan(10)
    expect(Object.keys(messages.inspo.newLooks.styles).sort()).toEqual([...styles, 'surprise'].sort())
  })

  it('stay off the dashboard while no server is connected', async () => {
    const { calls, view } = show({ enabled: false })
    await waitFor(() => expect(calls).toEqual(['GET /try-on/photo']))
    expect(view.container).toBeEmptyDOMElement()
  })

  it('say in Inspo what is missing', async () => {
    show({ enabled: false, panel: true })
    expect(await screen.findByText(/need a ComfyUI server/)).toBeInTheDocument()
  })

  it('ask for a photo first', async () => {
    const { calls } = show({ photo: false })
    expect(await button('Add a photo of me')).toBeDisabled()
    expect(calls).not.toContain('GET /new-looks')
  })

  it('are made when asked for', async () => {
    show()
    fireEvent.click(await button('Show me three new looks'))
    expect(await screen.findByRole('heading', { name: 'Rock' })).toBeInTheDocument()
    expect(screen.getByText(/The picture is being made/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Show me three/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /I like/ })).not.toBeInTheDocument()
  })

  it('can come every morning', async () => {
    const { bodies } = show()
    const daily = await screen.findByRole('switch', { name: /every morning/ })
    fireEvent.click(daily)
    await waitFor(() => expect(daily).toBeChecked())
    expect(bodies).toEqual([{ enabled: true }])
  })

  it('show the clothes and put one on the wishlist', async () => {
    const { calls, bodies } = show({ today: [look('l1', 'cityMinimal')] })
    expect(await screen.findByAltText(/City minimalist, made by AI/)).toBeInTheDocument()
    const clothes = screen.getByRole('list', { name: 'Clothes of the look City minimalist' })
    expect(within(clothes).getByText('Sweater (Turtleneck, Cream)')).toBeInTheDocument()
    fireEvent.click(await button('Add Sweater (Turtleneck, Cream) to wishlist'))
    expect(await button('On your wishlist')).toBeDisabled()
    expect(calls).toContain('POST /inspo/wishlist/pieces')
    expect(bodies).toEqual([
      { type: 'sweater', color: 'cream', pattern: 'solid', formality: null },
    ])
  })

  it('can be liked and tried again', async () => {
    const failed = { status: 'failed', image_url: null, error_code: 'COMFYUI_UNREACHABLE' }
    const { calls, bodies } = show({ today: [look('l1', 'rock'), look('l2', 'preppy', failed)] })
    fireEvent.click(await button('I like the look Rock'))
    await waitFor(() => expect(calls).toContain('PATCH /new-looks/l1'))
    expect(bodies).toEqual([{ liked: true }])
    fireEvent.click(await button('Try the picture of Preppy again'))
    await waitFor(() => expect(calls).toContain('POST /new-looks/l2/retry'))
  })

  it('keep the liked ones of earlier days in Inspo', async () => {
    const today = look('l1', 'rock', { liked: true })
    show({ today: [today], liked: [today, look('l0', 'riviera', { liked: true })], panel: true })
    expect(await screen.findByRole('heading', { name: 'Looks you liked' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Riviera' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { name: 'Rock' })).toHaveLength(1)
  })
})
