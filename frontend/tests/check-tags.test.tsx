import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { describe, expect, it, vi } from 'vitest'
import { CheckTags, CheckTagsButton } from '@/components/check-tags'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['wardrobe', 'errors', 'common', 'constants', 'outfits'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

const doubtful = (more = {}) => ({
  id: 'i1', name: 'Hoodie', type: 'hoodie', description: 'This navy hoodie has a drawstring.',
  image_url: '/a.jpg', medium_url: null, color: ['gray', 'navy'], pattern: null, ...more,
})

function show(first: object[], { refused = false, reminder = false } = {}) {
  let items = first
  const saved: object[] = []
  global.fetch = vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method !== 'PATCH') return Response.json(items)
    saved.push(JSON.parse(String(init.body)))
    if (refused) return Response.json({ detail: 'no' }, { status: 500 })
    items = []
    return Response.json({ id: 'i1', type: 'hoodie', tags: {} })
  }) as unknown as typeof fetch
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        {reminder ? <CheckTagsButton /> : <CheckTags />}
      </QueryClientProvider>
    </NextIntlClientProvider>,
  )
  return saved
}

const press = async (name: RegExp) => fireEvent.click(await screen.findByRole('button', { name }))

describe('checking the tags', () => {
  it.each([[/Navy/, 'navy'], [/Gray/, 'gray']])('saves one answer at once: %s', async (name, value) => {
    const saved = show([doubtful()])
    await press(name)
    expect(await screen.findByText('Nothing to check')).toBeTruthy()
    expect(saved).toEqual([{ primary_color: value }])
  })

  it('waits for both answers and saves them together', async () => {
    const saved = show([doubtful({ pattern: ['striped', 'solid'] })])
    await press(/Navy/)
    expect((await screen.findByRole('button', { name: /Navy/ })).getAttribute('aria-pressed')).toBe('true')
    expect(saved).toEqual([])
    await press(/Solid/)
    await waitFor(() => expect(saved).toEqual([{ primary_color: 'navy', tags: { pattern: 'solid' } }]))
  })

  it('keeps the item when saving fails', async () => {
    const saved = show([doubtful()], { refused: true })
    await press(/Navy/)
    await waitFor(() => expect(saved).toHaveLength(1))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Navy/ }).getAttribute('aria-pressed')).toBe('false'))
  })

  it('leads to the item for another value', async () => {
    show([doubtful()])
    const link = await screen.findByRole('link', { name: 'Something else' })
    expect(link.getAttribute('href')).toBe('/dashboard/wardrobe?item=i1')
  })

  it('is offered on the wardrobe page only when there is something to check', async () => {
    show([doubtful()], { reminder: true })
    const link = await screen.findByRole('link', { name: 'Check the tags of 1 item' })
    expect(link.getAttribute('href')).toBe('/dashboard/wardrobe/check-tags')
  })

  it('has no reminder when all is well', async () => {
    show([], { reminder: true })
    await waitFor(() => expect(global.fetch).toHaveBeenCalled())
    await new Promise((done) => setTimeout(done, 20))
    expect(screen.queryByRole('link')).toBeNull()
  })
})
