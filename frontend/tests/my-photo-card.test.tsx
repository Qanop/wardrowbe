import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { describe, expect, it, vi } from 'vitest'
import { MyPhotoCard } from '@/components/my-photo-card'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['settings', 'outfits', 'common', 'errors'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

function show(photo: object) {
  const calls: string[] = []
  global.fetch = vi.fn(async (_: string, init?: RequestInit) => {
    calls.push(init?.method ?? 'GET')
    return init?.method === 'DELETE' ? new Response(null, { status: 204 }) : Response.json(photo)
  }) as unknown as typeof fetch
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={new QueryClient()}><MyPhotoCard /></QueryClientProvider>
    </NextIntlClientProvider>,
  )
  return calls
}

describe('my photo in the settings', () => {
  it('is not there without a ComfyUI', async () => {
    const calls = show({ enabled: false, image_url: null })
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(screen.queryByText('My photo')).toBeNull()
  })

  it('offers to add one', async () => {
    show({ enabled: true, image_url: null })
    expect(await screen.findByRole('button', { name: 'Add a photo of me' })).toBeDisabled()
  })

  it('shows it, replaces it after a new confirmation and deletes it', async () => {
    const calls = show({ enabled: true, image_url: '/me.jpg' })
    expect(await screen.findByAltText('Your photo')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Use another photo' }))
    expect(screen.getByRole('checkbox')).not.toBeChecked()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByRole('button', { name: 'Delete my photo' }))
    await waitFor(() => expect(calls).toContain('DELETE'))
  })
})
