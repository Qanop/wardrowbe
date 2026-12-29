import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(listed.param),
}))

const listed = vi.hoisted(() => ({
  items: [] as Array<Record<string, unknown>>,
  param: '',
}))
const dialog = vi.hoisted(() => ({
  props: {} as {
    item?: { id: string } | null
    browse?: { position: number; total: number; onPrevious?: () => void; onNext?: () => void }
  },
}))

vi.mock('@/lib/hooks/use-items', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/hooks/use-items')>()
  const query = { data: undefined, isLoading: false, error: null }
  const mutation = { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }
  return {
    ...actual,
    useItems: (_: unknown, page: number, size: number) => ({
      ...query,
      data: { items: listed.items.slice((page - 1) * size, page * size), total: listed.items.length },
    }),
    useItem: () => query,
    useItemTypes: () => query,
    useTaggingProgress: () => query,
    usePhotoJobRefresh: () => undefined,
    useReanalyzeItem: () => mutation,
    useCancelAnalysis: () => mutation,
    useBulkDeleteItems: () => mutation,
    useBulkReanalyzeItems: () => mutation,
    useBulkCancelAnalysis: () => mutation,
    useBulkRotateItems: () => mutation,
    useBulkRemoveBackgroundItems: () => mutation,
    useRemoveBackground: () => mutation,
  }
})

vi.mock('@/lib/hooks/use-try-on', () => ({ useTryOnPhoto: () => ({ data: undefined }) }))
vi.mock('@/lib/hooks/use-ironing', () => ({
  useBulkIronItems: () => ({ isPending: false }),
  useIroningOverview: () => ({ data: { items: { i1: 'ready' } } }),
}))
vi.mock('@/lib/hooks/use-user', () => ({ useUserTimezone: () => 'UTC' }))
vi.mock('@/lib/hooks/use-features', () => ({ useAiUiEnabled: () => true }))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: undefined }) }))

vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useClothingTypes: () => [],
  useClothingColors: () => [],
  useSubtypeLabel: () => (value: string) => value,
  useTypeLabel: () => (value: string) => value,
}))

vi.mock('@/components/add-item-dialog', () => ({ AddItemDialog: () => null }))
vi.mock('@/components/analysis-queue-panel', () => ({ AnalysisQueuePanel: () => null }))
vi.mock('@/components/iron-photo', () => ({ ChooseVersionsButton: () => null }))
vi.mock('@/components/check-tags', () => ({ CheckTagsButton: () => null }))
vi.mock('@/components/item-detail-dialog', () => ({
  ItemDetailDialog: (props: typeof dialog.props) => {
    dialog.props = props
    return null
  },
}))
vi.mock('@/components/bulk-action-toolbar', () => ({ BulkActionToolbar: () => null }))
vi.mock('@/components/export-dialog', () => ({ ExportDialog: () => null }))

describe('WardrobePage add buttons', () => {
  it('names both the phone and desktop add buttons', () => {
    render(<WardrobePage />)

    expect(screen.getAllByRole('button', { name: 'actions.addItem' })).toHaveLength(2)
  })
})

describe('WardrobePage item card', () => {
  afterEach(() => {
    listed.items = []
  })

  it('shows the whole photo instead of cropping a tall garment', () => {
    listed.items = [
      {
        id: 'i1',
        type: 'dress',
        name: 'Maxi dress',
        status: 'ready',
        processing_kind: null,
        favorite: false,
        needs_wash: false,
        primary_color: 'red',
        colors: ['red'],
        tags: {},
        wear_count: 0,
        last_worn_at: null,
        thumbnail_url: '/dress-thumb.jpg',
        image_url: '/dress.jpg',
        updated_at: '2026-12-01T00:00:00Z',
      },
    ]
    render(<WardrobePage />)

    expect(screen.getByRole('img', { name: 'ironing.states.ready' })).toBeInTheDocument()
    const photo = screen.getByAltText('Maxi dress')
    expect(photo).toHaveClass('object-contain')
    expect(photo).not.toHaveClass('object-cover')
  })
})

describe('WardrobePage browsing in the item window', () => {
  const piece = (id: string) => ({
    id, type: 'dress', name: id, status: 'ready', colors: [], tags: {}, wear_count: 0,
    image_url: `/${id}.jpg`, updated_at: '2026-12-01T00:00:00Z',
  })
  const open = (item: string, count: number) => {
    listed.items = Array.from({ length: count }, (_, n) => piece(`p${n + 1}`))
    listed.param = `item=${item}&pageSize=10`
    return render(<WardrobePage />)
  }
  const go = (way: 'onPrevious' | 'onNext') => act(() => dialog.props.browse![way]!())
  afterEach(() => {
    listed.items = []
    listed.param = ''
  })

  it('goes on to the next page and back', () => {
    open('p9', 12)
    go('onNext')
    expect(dialog.props.item?.id).toBe('p10')
    go('onNext')
    expect(dialog.props.item?.id).toBe('p11')
    expect(dialog.props.browse).toMatchObject({ position: 11, total: 12 })
    go('onPrevious')
    expect(dialog.props.item?.id).toBe('p10')
  })

  it('ends at the first and the last item', () => {
    open('p1', 2)
    expect(dialog.props.browse?.onPrevious).toBeUndefined()
    go('onNext')
    expect(dialog.props.browse?.onNext).toBeUndefined()
  })

  it('goes on from its old place when the item has left the filtered list', () => {
    const { rerender } = open('p2', 3)
    listed.items = [piece('p1'), piece('p3')]
    rerender(<WardrobePage />)
    go('onNext')
    expect(dialog.props.item?.id).toBe('p3')
  })
})
