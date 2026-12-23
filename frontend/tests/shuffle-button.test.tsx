import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { toast } from 'sonner'
import { beforeEach, expect, it, vi } from 'vitest'
import { CanvasPanel } from '@/components/studio/canvas-panel'
import { ShuffleButton } from '@/components/studio/shuffle-button'
import type { StudioItem } from '@/lib/studio/editor-state'

vi.mock('sonner', () => ({ toast: { info: vi.fn(), error: vi.fn() } }))

const shirt: StudioItem = { id: 'shirt', type: 'shirt', name: 'Shirt', image_url: '/big.jpg' }
const jeans: StudioItem = { id: 'jeans', type: 'jeans', name: 'Jeans' }
const chinos = { id: 'chinos', type: 'pants', name: 'Chinos', primary_color: 'beige', thumbnail_url: null }

function shuffle(answer: () => Response) {
  const onShuffled = vi.fn()
  const bodies: unknown[] = []
  global.fetch = vi.fn(async (_url: string, init?: RequestInit) => {
    bodies.push(JSON.parse(String(init?.body)))
    return answer()
  }) as unknown as typeof fetch
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ShuffleButton
        items={[shirt, jeans]}
        unlocked={new Set(['jeans'])}
        occasion="casual"
        onShuffled={onShuffled}
      />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: /shuffle/ }))
  return { onShuffled, bodies }
}

beforeEach(() => vi.clearAllMocks())

it('keeps the locked pieces and brings in the others', async () => {
  const { onShuffled, bodies } = shuffle(() =>
    Response.json({ items: [{ ...shirt, thumbnail_url: null }, chinos] }),
  )
  await waitFor(() => expect(onShuffled).toHaveBeenCalledWith([shirt, chinos]))
  expect(bodies).toEqual([{ locked: ['shirt'], shown: ['shirt', 'jeans'], occasion: 'casual' }])
})

it('says so when the clothes allow no other outfit', async () => {
  const { onShuffled } = shuffle(() => Response.json({ items: [shirt, jeans] }))
  await waitFor(() => expect(toast.info).toHaveBeenCalled())
  expect(onShuffled).not.toHaveBeenCalled()
})

it('leaves the canvas alone when it fails', async () => {
  const { onShuffled } = shuffle(() => Response.json({ detail: 'x' }, { status: 500 }))
  await waitFor(() => expect(toast.error).toHaveBeenCalled())
  expect(onShuffled).not.toHaveBeenCalled()
})

it('shows which pieces are locked', () => {
  const onToggleLock = vi.fn()
  render(
    <CanvasPanel
      items={[shirt, jeans]}
      onRemove={vi.fn()}
      unlocked={new Set(['jeans'])}
      onToggleLock={onToggleLock}
    />,
  )
  const [first, second] = screen.getAllByRole('button', { name: /lockItem/ })
  expect(first).toHaveAttribute('aria-pressed', 'true')
  expect(second).toHaveAttribute('aria-pressed', 'false')
  fireEvent.click(second)
  expect(onToggleLock).toHaveBeenCalledWith('jeans')
})
