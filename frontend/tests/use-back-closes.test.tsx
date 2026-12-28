import { act, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useBackCloses } from '@/lib/hooks/use-back-closes'

function Window({ open = true, onClose }: { open?: boolean; onClose: () => void }) {
  useBackCloses(open, onClose)
  return null
}

const settle = () => act(() => new Promise<void>((done) => setTimeout(done, 5)))
const overlay = () => window.history.state?.overlay
async function back() {
  const here = overlay()
  window.history.replaceState(here > 1 ? { overlay: here - 1 } : null, '')
  await act(async () => { window.dispatchEvent(new PopStateEvent('popstate')) })
}

describe('useBackCloses', () => {
  const go = vi.spyOn(window.history, 'go').mockImplementation(() => {})
  beforeEach(() => {
    window.history.replaceState(null, '')
    go.mockClear()
  })
  afterEach(() => window.history.replaceState(null, ''))

  it('closes the top window first', async () => {
    const [item, ironing] = [vi.fn(), vi.fn()]
    const view = render(<Window key="item" onClose={item} />)
    await settle()
    view.rerender(<><Window key="item" onClose={item} /><Window key="iron" onClose={ironing} /></>)
    await settle()
    await back()
    expect(ironing).toHaveBeenCalledOnce()
    expect(item).not.toHaveBeenCalled()
  })

  it('takes its entry along when it is closed in another way', async () => {
    const { rerender } = render(<Window onClose={() => {}} />)
    await settle()
    expect(overlay()).toBe(1)
    rerender(<Window open={false} onClose={() => {}} />)
    await settle()
    expect(go).toHaveBeenCalledExactlyOnceWith(-1)
  })

  it('leaves in one step when two close together', async () => {
    const both = (open: boolean) => (
      <><Window key="iron" open={open} onClose={() => {}} /><Window key="zoom" open={open} onClose={() => {}} /></>
    )
    const { rerender } = render(both(true))
    await settle()
    expect(overlay()).toBe(2)
    rerender(both(false))
    await settle()
    expect(go).toHaveBeenCalledExactlyOnceWith(-2)
  })

  it('does not go back after a link led to another page', async () => {
    const { unmount } = render(<Window onClose={() => {}} />)
    await settle()
    window.history.pushState(null, '', '/elsewhere')
    unmount()
    await settle()
    expect(go).not.toHaveBeenCalled()
  })
})
