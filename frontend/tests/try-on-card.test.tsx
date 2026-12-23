import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TryOnCard } from '@/components/try-on-card'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['outfits', 'errors', 'inspo', 'constants'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)
const NONE = { status: 'none', image_url: null, error_code: null }
const READY = { status: 'ready', image_url: '/picture.jpg', error_code: null }

/** A small stand-in for the server, so that each test sees what a refetch would bring. */
function show({ enabled = true, photo = true, picture = NONE as object, improved = NONE as object } = {}) {
  const state = { photo, picture, improved }
  const calls: string[] = []
  const forms: FormData[] = []
  const bodies: unknown[] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const call = `${init?.method ?? 'GET'} ${String(url).replace('/api/v1', '')}`
    calls.push(call)
    if (init?.body instanceof FormData) forms.push(init.body)
    else if (init?.body) bodies.push(JSON.parse(String(init.body)))
    switch (call) {
      case 'POST /try-on/photo':
        state.photo = true
        return Response.json({ enabled, image_url: '/me.jpg' })
      case 'GET /try-on/photo':
        return Response.json({ enabled, image_url: state.photo ? '/me.jpg' : null })
      case 'POST /try-on/outfits/o1':
        state.picture = { ...state.picture, status: 'working', error_code: null }
        return Response.json(state.picture, { status: 202 })
      case 'GET /try-on/outfits/o1/improved':
        return Response.json(state.improved)
      case 'POST /try-on/outfits/o1/improved':
        state.improved = { ...state.improved, status: 'working' }
        return Response.json(state.improved, { status: 202 })
      case 'POST /inspo/wishlist/pieces':
        return new Response(null, { status: 204 })
      case 'GET /try-on/outfits/o1':
        return Response.json(state.picture)
      case 'DELETE /try-on/photo':
        state.photo = false
        state.picture = NONE
        return new Response(null, { status: 204 })
      default:
        state.picture = NONE
        return new Response(null, { status: 204 })
    }
  }) as unknown as typeof fetch
  const view = render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={new QueryClient()}>
        <TryOnCard outfitId="o1" />
      </QueryClientProvider>
    </NextIntlClientProvider>,
  )
  return { calls, forms, bodies, view }
}

// Radix scrolls to the open option, which jsdom cannot do.
Element.prototype.scrollIntoView = vi.fn()

const button = (name: string) => screen.findByRole('button', { name })

afterEach(() => vi.unstubAllGlobals())

describe('the try-on card', () => {
  it('stays hidden while no server is connected', async () => {
    const { calls, view } = show({ enabled: false })
    await waitFor(() => expect(calls).toContain('GET /try-on/photo'))
    expect(view.container).toBeEmptyDOMElement()
    expect(calls).toHaveLength(1)
  })

  it('takes a photo only after the user confirmed who it shows', async () => {
    const { forms } = show({ photo: false })
    const add = await button('Add a photo of me')
    expect(add).toBeDisabled()

    fireEvent.click(screen.getByRole('checkbox', { name: /18 or older/ }))
    expect(add).toBeEnabled()
    fireEvent.change(screen.getByLabelText('Add a photo of me', { selector: 'input' }), {
      target: { files: [new File(['x'], 'me.jpg', { type: 'image/jpeg' })] },
    })

    await button('Make a picture')
    expect(forms[0].get('own_adult_photo')).toBe('true')
  })

  it('shows that a picture is being made', async () => {
    show()
    fireEvent.click(await button('Make a picture'))
    expect(await screen.findByText(/being made/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Make a picture' })).toBeNull()
    fireEvent.click(await button('Stop'))
    await button('Make a picture')
  })

  it('keeps the pose of the photo until the user picks another one', async () => {
    const { bodies } = show({ picture: READY })
    fireEvent.click(await button('Make it again'))
    await waitFor(() => expect(bodies).toEqual([{ pose: 'photo' }]))
    expect(await screen.findByText(/being made/)).toBeInTheDocument()
    expect(screen.queryByRole('combobox')).toBeNull()
  })

  it('sends the chosen pose and warns that the back is made up', async () => {
    const { bodies } = show({ picture: READY })
    fireEvent.keyDown(await screen.findByRole('combobox', { name: 'Pose' }), { key: 'Enter' })
    expect(screen.queryByText(/makes up/)).toBeNull()
    fireEvent.click(await screen.findByRole('option', { name: 'From behind' }))
    expect(await screen.findByText(/makes up/)).toBeInTheDocument()
    fireEvent.click(await button('Make it again'))
    await waitFor(() => expect(bodies).toEqual([{ pose: 'back' }]))
  })

  it('shows a finished picture and says that AI made it', async () => {
    show({ picture: READY })
    expect(await screen.findByAltText('You in this outfit, made by AI')).toBeInTheDocument()
    expect(screen.getByText(/Made by AI/)).toBeInTheDocument()
    await button('Make it again')
  })

  it('says why a picture failed and keeps the last good one', async () => {
    show({ picture: { ...READY, status: 'failed', error_code: 'COMFYUI_UNREACHABLE' } })
    expect(await screen.findByText(/may be switched off/)).toBeInTheDocument()
    expect(screen.getByAltText('You in this outfit, made by AI')).toBeInTheDocument()
  })

  it('asks before it deletes the photo and every picture', async () => {
    const ask = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true)
    vi.stubGlobal('confirm', ask)
    const { calls } = show({ picture: READY })
    const remove = await button('Delete my photo')
    fireEvent.click(remove)
    expect(calls).not.toContain('DELETE /try-on/photo')
    fireEvent.click(remove)
    await button('Add a photo of me')
  })

  it('improves an outfit, says what changed and offers to wish for what is new', async () => {
    const improved = {
      ...READY,
      image_url: '/improved.jpg',
      changes: {
        owned: [{ id: 'w1', name: 'My watch', type: 'watch', thumbnail_url: null }],
        ideas: [{ type: 'belt', color: 'brown' }],
        wear: 'tucked',
        pose: 'walking',
      },
    }
    const { calls, bodies } = show({ picture: READY, improved })
    expect(await screen.findByText('My watch')).toBeInTheDocument()
    expect(screen.getByText('Tuck the top in')).toBeInTheDocument()
    expect(screen.getByText('Walking')).toBeInTheDocument()

    fireEvent.click(await button('Add Belt (Brown) to wishlist'))
    expect(await button('On your wishlist')).toBeDisabled()
    expect(bodies).toEqual([{ type: 'belt', color: 'brown', pattern: null, formality: null }])

    fireEvent.click(await button('Another idea'))
    expect(await screen.findByText(/being made/)).toBeInTheDocument()
    expect(calls).toContain('POST /try-on/outfits/o1/improved')
    await button('Make it again')
  })
})
