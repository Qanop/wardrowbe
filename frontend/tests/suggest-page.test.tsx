import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import SuggestPage from '@/app/dashboard/suggest/page'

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
