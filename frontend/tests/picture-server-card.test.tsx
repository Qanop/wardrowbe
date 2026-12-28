import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { useState } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { describe, expect, it, vi } from 'vitest'
import { PictureServerCard } from '@/components/picture-server-card'
import type { PictureServer } from '@/lib/types'

vi.unmock('next-intl')

const messages = Object.fromEntries(
  ['settings', 'errors'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)
const OWN = { url: 'http://192.0.2.7:8188', shares_gpu: true }

function show({
  own = null as PictureServer | null,
  fallback = null as string | null,
  answer = { status: 'connected', version: '0.49.3', devices: ['GPU'], missing: [] } as object,
  canWake = false,
  signals = [] as string[],
} = {}) {
  const tested: unknown[] = []
  const saved: (PictureServer | null)[] = []
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/server-defaults')) {
      return Response.json({ ai: null, picture_server: fallback, can_wake: canWake })
    }
    if (String(url).endsWith('/wake')) {
      signals.push(String(url))
      return Response.json({ sent: true })
    }
    tested.push(init?.body ? JSON.parse(String(init.body)) : null)
    return Response.json(answer)
  }) as unknown as typeof fetch
  function Page() {
    const [value, setValue] = useState(own)
    return (
      <PictureServerCard
        value={value}
        onChange={(next) => {
          saved.push(next)
          setValue(next)
        }}
      />
    )
  }
  render(
    <NextIntlClientProvider locale="en" messages={messages}>
      <QueryClientProvider client={new QueryClient()}>
        <Page />
      </QueryClientProvider>
    </NextIntlClientProvider>,
  )
  return { tested, saved }
}

const address = () => screen.getByLabelText('Address')
const testButton = () => screen.getByRole('button', { name: 'Test Connection' })
const type = (value: string) => fireEvent.change(address(), { target: { value } })

describe('the picture server card', () => {
  it('says that try-on is hidden while there is no server', async () => {
    show()
    expect(await screen.findByText(/stays hidden/)).toBeInTheDocument()
    expect(testButton()).toBeDisabled()
    expect(screen.queryByRole('switch')).toBeNull()
  })

  it('names and tests the default of the server', async () => {
    const { tested } = show({ fallback: 'laptop:8188' })
    expect(await screen.findByText('Set on the server')).toBeInTheDocument()
    expect(address()).toHaveValue('laptop:8188')
    expect(address()).toBeDisabled()
    fireEvent.click(testButton())
    expect(await screen.findByText('Connected to ComfyUI 0.49.3')).toBeInTheDocument()
    expect(tested).toEqual([null])
  })

  it('wakes the computer of the server, and not one of the user', async () => {
    const signals: string[] = []
    const { tested } = show({ fallback: 'laptop:8188', canWake: true, signals })
    fireEvent.click(await screen.findByRole('button', { name: 'Wake up' }))
    expect(await screen.findByText('Connected to ComfyUI 0.49.3')).toBeInTheDocument()
    expect(signals).toHaveLength(1)
    expect(tested).toEqual([null])
    fireEvent.click(screen.getByRole('button', { name: 'Use my own server instead' }))
    expect(screen.queryByRole('button', { name: 'Wake up' })).toBeNull()
  })

  it('has no button for a server that cannot wake it', async () => {
    show({ fallback: 'laptop:8188' })
    await screen.findByText('Set on the server')
    expect(screen.queryByRole('button', { name: 'Wake up' })).toBeNull()
  })

  it('lets the user take their own server and go back', async () => {
    const { saved } = show({ fallback: 'laptop:8188' })
    fireEvent.click(await screen.findByRole('button', { name: 'Use my own server instead' }))
    expect(address()).toBeEnabled()
    expect(address()).toHaveValue('')
    type(OWN.url)
    // Emptied to type another one.
    type('')
    expect(address()).toBeEnabled()
    type(OWN.url)
    fireEvent.click(screen.getByRole('button', { name: "Use the server's setting" }))
    expect(address()).toBeDisabled()
    expect(address()).toHaveValue('laptop:8188')
    expect(saved.at(-1)).toBeNull()
  })

  it('takes an address and gives it up when the field is emptied', () => {
    const { saved } = show()
    type('laptop:8188')
    expect(screen.getByText(/Start with http/)).toBeInTheDocument()
    expect(testButton()).toBeDisabled()
    type(OWN.url)
    expect(testButton()).toBeEnabled()
    fireEvent.click(screen.getByRole('switch'))
    type('')
    expect(saved.slice(1)).toEqual([{ ...OWN, shares_gpu: false }, OWN, null])
  })

  it('names the model files that are missing', async () => {
    const { tested } = show({
      own: OWN,
      answer: { status: 'connected', version: '1', devices: [], missing: ['a.safetensors', 'b'] },
    })
    fireEvent.click(testButton())
    expect(await screen.findByText(/Missing.*: a\.safetensors, b/)).toBeInTheDocument()
    expect(tested).toEqual([OWN])
  })

  it('explains a computer that is still waking up, until the address changes', async () => {
    show({ own: OWN, answer: { status: 'error', error_code: 'COMFYUI_WAKING' } })
    fireEvent.click(testButton())
    expect(await screen.findByText(/test again in a minute/)).toBeInTheDocument()
    type('http://192.0.2.8:8188')
    await waitFor(() => expect(screen.queryByText(/test again in a minute/)).toBeNull())
  })
})
