import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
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
