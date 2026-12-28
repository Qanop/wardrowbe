import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { describe, expect, it, vi } from 'vitest'
import { ChooseVersionsButton, IronPhotoButton } from '@/components/iron-photo'
import type { Item } from '@/lib/types'

vi.unmock('next-intl')
// There is no canvas here to pick from.
vi.mock('@/components/color-eyedropper', () => ({
  ColorEyedropper: ({ trigger, onColorSelect, exact }: {
    trigger: React.ReactNode
    onColorSelect: (color: string) => void
    exact?: boolean
  }) => <div onClick={() => onColorSelect(exact ? '#2f4a36' : 'green')}>{trigger}</div>,
}))

const messages = Object.fromEntries(
  ['wardrobe', 'errors', 'common'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

const version = (id: string, more = {}) => ({
  id, status: 'ready', image_url: `/${id}.jpg`, error_code: null, ...more,
})
const waiting = (id: string) => version(id, { status: 'working', image_url: null })

function show({ item = {}, enabled = true, versions = [] as object[], refused = false, compact = false, overview = {}, reminder = false } = {}) {
  const state = { versions }
  const calls: string[] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const call = `${init?.method ?? 'GET'} ${String(url).replace('/api/v1', '')}`
    calls.push(call)
    switch (call) {
      case 'GET /try-on/photo':
        return Response.json({ enabled, image_url: null })
      case 'POST /items/i1/ironing':
        if (refused) return Response.json({ error_code: 'TRY_ON_DISABLED' }, { status: 503 })
        state.versions = ['n1', 'n2', 'n3'].map(waiting)
        return Response.json(state, { status: 202 })
      case 'GET /items/i1/ironing':
        return Response.json(state)
      case 'GET /ironing':
        return Response.json({ items: overview })
      case 'GET /items/i2':
        return Response.json({ id: 'i2', name: 'Red shirt', type: 'shirt', status: 'ready', image_url: '/red.jpg' })
      case 'GET /items/i2/ironing':
        return Response.json({ versions: [version('r1')] })
      case 'POST /items/i1/ironing/v2/use':
        return Response.json({ id: 'i1' })
      default:
        return new Response(null, { status: 204 })
    }
  }) as unknown as typeof fetch
  const shirt = { id: 'i1', type: 'shirt', status: 'ready', image_url: '/mine.jpg', ...item } as Item
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={new QueryClient()}>
        {reminder ? <ChooseVersionsButton /> : <IronPhotoButton item={shirt} compact={compact} />}
      </QueryClientProvider>
    </NextIntlClientProvider>,
  )
  return calls
}

const button = (name: string) => screen.findByRole('button', { name })
const open = async () => fireEvent.click(await button('Iron this item'))

describe('ironing a photo', () => {
  it.each([
    ['no server is connected', { enabled: false }],
    ['the item is a pair of shoes', { item: { type: 'boots' } }],
    ['the item is put away', { item: { is_archived: true } }],
  ])('is not offered when %s', async (_, options) => {
    const calls = show(options)
    await waitFor(() => expect(calls).toContain('GET /try-on/photo'))
    await new Promise((done) => setTimeout(done, 20))
    expect(screen.queryByRole('button')).toBeNull()
  })

  it.each([false, true])('starts with the one click, as an icon: %s', async (compact) => {
    const calls = show({ compact })
    await open()
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Ironing'))
    expect(screen.getAllByText(/^Version \d$/)).toHaveLength(3)
    expect(screen.queryByRole('button', { name: 'Three new versions' })).toBeNull()
    expect(calls.filter((call) => call.startsWith('POST'))).toEqual(['POST /items/i1/ironing'])
  })

  it('keeps versions that wait for a choice, and does not start again after the last is gone', async () => {
    const calls = show({ versions: [version('v1')] })
    await open()
    await button('Use version 1')
    fireEvent.click(await button('Keep my photo'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(calls).not.toContain('POST /items/i1/ironing')
  })

  it('offers to try again when it could not start', async () => {
    const calls = show({ refused: true })
    await open()
    fireEvent.click(await button('Iron it'))
    const asked = () => calls.filter((call) => call.startsWith('POST'))
    await waitFor(() => expect(asked()).toHaveLength(2))
  })

  it('lets the user take a finished one while others are still made', async () => {
    const calls = show({ versions: [version('v1'), version('v2'), waiting('v3')] })
    await open()
    fireEvent.click(await button('Use version 2'))
    await waitFor(() => expect(calls).toContain('POST /items/i1/ironing/v2/use'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('goes on with the next item that waits for a choice', async () => {
    const calls = show({
      versions: [version('v1'), version('v2')],
      overview: { i1: 'ready', i2: 'ready', i3: 'working' },
    })
    await open()
    await button('Next to choose (1)')
    fireEvent.click(await button('Use version 2'))
    expect(await screen.findByText('Iron: Red shirt')).toBeInTheDocument()
    await button('Use version 1')
    expect(screen.queryByRole('button', { name: /Next to choose/ })).toBeNull()
    expect(calls).not.toContain('POST /items/i2/ironing')
    fireEvent.click(await button('Keep my photo'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('reminds of the versions to choose from and opens them', async () => {
    show({ reminder: true, overview: { i2: 'ready', i3: 'working', i4: 'failed' } })
    fireEvent.click(await button('Choose a version for 1 item'))
    expect(await screen.findByText('Iron: Red shirt')).toBeInTheDocument()
    fireEvent.click(await button('Keep my photo'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('does not remind when there is nothing to choose', async () => {
    const calls = show({ reminder: true, overview: { i3: 'working' } })
    await waitFor(() => expect(calls).toContain('GET /ironing'))
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('compares with the photo the user took once a version is shown', async () => {
    show({ item: { is_ironed: true, original_image_url: '/taken.jpg' }, versions: [version('v1')] })
    await open()
    const taken = await button('Enlarge: Your photo')
    expect(taken.querySelector('img')?.getAttribute('src')).toContain('taken.jpg')
  })

  it('says why one failed and makes three others', async () => {
    const off = { status: 'failed', image_url: null, error_code: 'COMFYUI_UNREACHABLE' }
    const calls = show({ versions: [version('v1'), version('v2', off), version('v3', off)] })
    await open()
    expect(await screen.findAllByText(messages.errors.COMFYUI_UNREACHABLE)).toHaveLength(2)
    fireEvent.click(await button('Three new versions'))
    await waitFor(() => expect(calls).toContain('POST /items/i1/ironing'))
  })

  it('sends what should be different along with the wish for new ones', async () => {
    const calls = show({ versions: [version('v1')] })
    await open()
    const box = await screen.findByLabelText('What should be different?')
    fireEvent.change(box, { target: { value: ' It is dark green ' } })
    fireEvent.click(await button('Three new versions'))
    await waitFor(() => expect(calls).toContain('POST /items/i1/ironing'))
    const [, init] = vi.mocked(global.fetch).mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(JSON.parse(String(init?.body))).toEqual({ corrections: 'It is dark green' })
    // Nothing to correct while new ones are made.
    await waitFor(() => expect(screen.queryByRole('textbox')).toBeNull())
  })

  it('compares a version with the photo on the full screen', async () => {
    show({ versions: [version('v1'), version('v2'), waiting('v3')] })
    await open()
    fireEvent.click(await button('Enlarge: Version 2'))
    expect(await screen.findByText('Compare')).toBeTruthy()
    // A touch that drags the zoomed picture ends in a click, too.
    const [mine, theirs] = screen.getAllByRole('button', { name: /^Enlarge: (Your photo|Version 2)$/ })
    fireEvent.click(theirs)
    expect(mine.querySelector('img')?.style.transform).toBe('scale(3)')
    expect(theirs.querySelector('img')?.style.transform).toBe('scale(3)')
    fireEvent.click(await button('Version 1'))
    expect(await button('Enlarge: Version 1')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Version 3' })).toBeNull()
  })

  it('takes the version that is compared, without going back', async () => {
    const calls = show({ versions: [version('v1'), version('v2')] })
    await open()
    fireEvent.click(await button('Enlarge: Version 1'))
    fireEvent.click(await button('Version 2'))
    // The window behind is hidden from everyone while two photos are compared.
    fireEvent.click(await button('Use version 2'))
    await waitFor(() => expect(calls).toContain('POST /items/i1/ironing/v2/use'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('keeps the photo', async () => {
    const calls = show({ versions: [version('v1')] })
    await open()
    fireEvent.click(await button('Keep my photo'))
    await waitFor(() => expect(calls).toContain('DELETE /items/i1/ironing'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('says that it waits for the computer', async () => {
    show({
      versions: [version('v1'), version('v2', { status: 'working', image_url: null, error_code: 'COMFYUI_UNREACHABLE' })],
    })
    await open()
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('starts by itself'))
  })

  it('sends the colour picked from the photo along', async () => {
    show({ versions: [version('v1')] })
    await open()
    fireEvent.click(await button('Pick the exact color'))
    fireEvent.click(await button('Remove the color'))
    fireEvent.click(await button('Pick the exact color'))
    expect(await button('Color: #2f4a36')).toBeInTheDocument()
    fireEvent.click(await button('Three new versions'))
    await waitFor(() => {
      const [, init] = vi.mocked(global.fetch).mock.calls.find(([, i]) => i?.method === 'POST')!
      expect(JSON.parse(String(init?.body))).toEqual({ color: '#2f4a36' })
    })
  })

  it('sends the tapped fixes, and only one of those that exclude each other', async () => {
    show({ versions: [version('v1')] })
    await open()
    for (const name of ['Long sleeves', 'Short sleeves', 'With pocket', 'With pocket', 'No collar']) {
      fireEvent.click(await button(name))
    }
    expect(await button('Long sleeves')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByRole('button', { name: 'Not sweatpants' })).toBeNull()
    fireEvent.click(await button('Three new versions'))
    await waitFor(() => {
      const [, init] = vi.mocked(global.fetch).mock.calls.find(([, i]) => i?.method === 'POST')!
      expect(JSON.parse(String(init?.body))).toEqual({ fixes: ['short_sleeves', 'no_collar'] })
    })
  })
})
