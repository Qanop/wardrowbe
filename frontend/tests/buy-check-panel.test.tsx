import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { describe, expect, it, vi } from 'vitest'
import { BuyCheckPanel } from '@/components/inspo/buy-check-panel'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['inspo', 'constants', 'common', 'errors'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

const owned = (id: string, name: string, type: string) => ({
  id, name, type, primary_color: 'white', wear_count: 0, last_worn_at: null, thumbnail_url: null,
})
const SHIRT = { type: 'shirt', color: 'white', pattern: 'solid', formality: 'casual', fit: null }
const BOOTS = { type: 'boots', color: 'black', pattern: null, formality: null, fit: null }

function show({ aiUi = true, answer = {} } = {}) {
  const sent: Record<string, unknown> = {}
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url).replace('/api/v1', '')
    if (path === '/health/features') return Response.json({ ai_ui_enabled: aiUi })
    if (path === '/inspo/buy-check/photo') return Response.json({ garments: [SHIRT, BOOTS] })
    sent[path] = JSON.parse(String(init?.body))
    if (path === '/inspo/wishlist/pieces') return new Response(null, { status: 204 })
    return Response.json({
      matches: [owned('i1', 'Oxford', 'shirt')],
      outfit_total: 4,
      outfits: [[owned('i2', 'Jeans', 'jeans'), owned('i3', 'Sneakers', 'sneakers')]],
      palette: 'best',
      ...answer,
    })
  }) as unknown as typeof fetch
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <NextIntlClientProvider locale="en" messages={messages} timeZone="UTC">
      <QueryClientProvider client={client}><BuyCheckPanel /></QueryClientProvider>
    </NextIntlClientProvider>,
  )
  return sent
}

const button = (name: string) => screen.getByRole('button', { name })
const fillFromPhoto = async () => {
  const file = new File(['x'], 'shop.jpg', { type: 'image/jpeg' })
  fireEvent.change(await screen.findByLabelText('Fill in from a photo'), { target: { files: [file] } })
  await screen.findByRole('button', { name: 'Boots (Black)' })
}

describe('buy check', () => {
  it('fills the form from a photo and shows similar pieces and new outfits', async () => {
    const sent = show()
    expect(button('Check it')).toBeDisabled()
    await fillFromPhoto()
    fireEvent.click(button('Check it'))

    expect(await screen.findByText('You already own something similar')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Oxford' })).toBeInTheDocument()
    expect(screen.getByText('It makes 4 new outfits with your clothes')).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Outfit 1' })).getAllByRole('link')).toHaveLength(2)
    expect(screen.getByText('The color is one of your best.')).toBeInTheDocument()
    expect(sent['/inspo/buy-check']).toEqual({
      type: 'shirt', color: 'white', pattern: 'solid', formality: 'casual',
    })
  })

  it('drops the answer when another piece is chosen', async () => {
    show()
    await fillFromPhoto()
    fireEvent.click(button('Check it'))
    await screen.findByRole('status')
    fireEvent.click(button('Boots (Black)'))

    await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
  })

  it.each([
    [{ outfit_total: 0, outfits: [] }, /makes no new outfit/],
    [{ outfit_total: null, outfits: [] }, /are not counted/],
    [{ matches: [] }, 'You own nothing like it yet'],
  ])('explains %j', async (answer, text) => {
    show({ answer })
    await fillFromPhoto()
    fireEvent.click(button('Check it'))
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it('puts the piece on the wishlist', async () => {
    const sent = show()
    await fillFromPhoto()
    fireEvent.click(button('Add to wishlist'))

    expect(await screen.findByRole('button', { name: 'On your wishlist' })).toBeDisabled()
    expect(sent['/inspo/wishlist/pieces']).toMatchObject({ type: 'shirt', color: 'white' })
  })

  it('offers no photo when AI is off', async () => {
    show({ aiUi: false })
    await waitFor(() => expect(global.fetch).toHaveBeenCalled())
    expect(screen.queryByLabelText('Fill in from a photo')).toBeNull()
    expect(screen.getByLabelText('Type')).toBeInTheDocument()
  })
})
