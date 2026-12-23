import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DismissOutfitDialog } from '@/components/dismiss-outfit-dialog'
import { DislikesCard } from '@/components/dislikes-card'
import { OutfitHistoryCard } from '@/components/outfit-history-card'
import { ApiError, api } from '@/lib/api'
import type { Outfit } from '@/lib/types'

vi.unmock('next-intl')
vi.mock('next/image', () => ({ default: () => null }))
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn() },
  setAccessToken: vi.fn(),
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const messages = Object.fromEntries(
  ['common', 'constants', 'outfits', 'history', 'learning', 'errors'].map((ns) => [
    ns,
    JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${ns}.json`), 'utf8')),
  ]),
)

const item = (id: string, type: string, name: string | null = null) => ({
  id,
  type,
  name,
  primary_color: null,
  thumbnail_url: null,
})
const outfit = {
  id: 'o1',
  occasion: 'office',
  status: 'pending',
  source: 'on_demand',
  items: [item('tee', 'shirt', 'Grey tee'), item('jeans', 'jeans', 'Old jeans'), item('shoes', 'sneakers')],
} as unknown as Outfit

const renderUi = (ui: React.ReactElement) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <NextIntlClientProvider locale="en" messages={messages}>
        {ui}
      </NextIntlClientProvider>
    </QueryClientProvider>,
  )
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }))

beforeEach(() => vi.clearAllMocks())

describe('DismissOutfitDialog', () => {
  const texts = messages.outfits.dismissDialog

  it('says what the choice does and sends the tapped pieces', () => {
    const onDismiss = vi.fn()
    renderUi(<DismissOutfitDialog outfit={outfit} onClose={vi.fn()} onDismiss={onDismiss} />)

    screen.getByText(texts.effectNone)
    click('Dismiss outfit')
    click('Grey tee')
    expect(screen.getByRole('button', { name: 'Grey tee' })).toHaveAttribute('aria-pressed', 'true')
    screen.getByText(texts.effectPiece)
    click('Dismiss outfit')
    click('Old jeans')
    screen.getByText(texts.effectClash)
    click('Dismiss outfit')
    click('Grey tee')
    click('Dismiss outfit')

    expect(onDismiss.mock.calls.map(([reason]) => reason)).toEqual([
      {},
      { item_ids: ['tee'] },
      { item_ids: ['tee', 'jeans'] },
      { item_ids: ['jeans'] },
    ])
  })

  it('offers the reasons about the whole outfit only while no piece is picked', () => {
    const onDismiss = vi.fn()
    renderUi(<DismissOutfitDialog outfit={outfit} onClose={vi.fn()} onDismiss={onDismiss} />)

    click('Not today')
    click(/^Wrong for: /)
    expect(onDismiss.mock.calls).toEqual([[{ reason: 'not_today' }], [{ reason: 'occasion' }]])
    click('Grey tee')
    expect(screen.queryByRole('button', { name: 'Not today' })).toBeNull()
  })
})

describe('OutfitHistoryCard', () => {
  it('asks for the reason first, and stays open when the request fails', async () => {
    vi.mocked(api.post).mockRejectedValueOnce(new ApiError('x', 500, {})).mockResolvedValueOnce({})
    renderUi(<OutfitHistoryCard outfit={outfit} onFeedback={vi.fn()} />)

    click('Dismiss')
    expect(api.post).not.toHaveBeenCalled()
    click('Grey tee')
    click('Dismiss outfit')
    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(screen.getByRole('button', { name: 'Grey tee' })).toHaveAttribute('aria-pressed', 'true')

    await waitFor(() => expect(screen.getByRole('button', { name: 'Dismiss outfit' })).toBeEnabled())
    click('Dismiss outfit')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(api.post).toHaveBeenLastCalledWith('/outfits/o1/reject', { item_ids: ['tee'] })
  })
})

describe('DislikesCard', () => {
  it('lists pieces and combinations, and forgets one', async () => {
    const [tee, jeans, shoes] = outfit.items
    vi.mocked(api.get).mockResolvedValue({ pieces: [tee], pairs: [[jeans, shoes]] })
    vi.mocked(api.post).mockResolvedValue(undefined)
    renderUi(<DislikesCard />)

    await screen.findByText('Grey tee')
    click(/^Forget: Old jeans \+ /)
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    expect(api.post).toHaveBeenCalledWith('/learning/dislikes/forget', { item_ids: ['jeans', 'shoes'] })
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2))
  })

  it('stays away when there is nothing to show', async () => {
    vi.mocked(api.get).mockResolvedValue({ pieces: [], pairs: [] })
    const { container } = renderUi(<DislikesCard />)
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })
})
