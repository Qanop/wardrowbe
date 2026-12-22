import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { StyleCheck } from '@/components/studio/style-check'
import type { StudioItem } from '@/lib/studio/editor-state'

const canvas: StudioItem[] = [
  { id: 'top', type: 'shirt', name: 'Check shirt' },
  { id: 'bottom', type: 'pants', name: 'Striped pants' },
]
const plain = { id: 'plain', type: 'pants', name: 'Plain pants', primary_color: 'gray', thumbnail_url: null }

function renderCheck(items: StudioItem[], findings: unknown[]) {
  const onReplace = vi.fn()
  global.fetch = vi.fn(async () => Response.json({ findings })) as unknown as typeof fetch
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StyleCheck items={items} occasion="casual" onReplace={onReplace} />
    </QueryClientProvider>,
  )
  return onReplace
}

it('swaps the piece of the same kind for the one picked', async () => {
  const onReplace = renderCheck(canvas, [
    { code: 'busyPatterns', tone: 'improve', garments: [0, 1], swaps: [plain] },
    { code: 'calmColors', tone: 'works', garments: [], swaps: [] },
  ])

  fireEvent.click(await screen.findByRole('button', { name: 'Plain pants' }))

  expect(onReplace).toHaveBeenCalledWith('bottom', expect.objectContaining(plain))
  expect(screen.getByText(/calmColors\.title/)).toBeInTheDocument()
})

it('says so when nothing clashes', async () => {
  renderCheck(canvas, [])

  expect(await screen.findByText(/noProblems/)).toBeInTheDocument()
})

it('does not ask about a single piece', () => {
  renderCheck(canvas.slice(0, 1), [])

  expect(global.fetch).not.toHaveBeenCalled()
})
