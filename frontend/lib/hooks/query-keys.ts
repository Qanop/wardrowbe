import type { ItemFilter } from '@/lib/types';
import type { OutfitFilters } from '@/lib/hooks/use-outfits';
import type { PairingFilters } from '@/lib/hooks/use-pairings';

// Invariant: the optimistic updaters call setQueriesData on queryKeys.items.all and
// queryKeys.outfits.all and assume every cache entry under those prefixes is a list response
// (for outfits, either one page or the infinite list's pages),
// so a single-item or single-outfit key must never be nested under ['items'] or ['outfits'].
const ITEMS = ['items'] as const;
const OUTFITS = ['outfits'] as const;
const CALENDAR_OUTFITS = ['calendarOutfits'] as const;
const PENDING_OUTFITS = ['pendingOutfits'] as const;
const FAMILY_OUTFITS = ['familyOutfits'] as const;
const ANALYTICS = ['analytics'] as const;
const LEARNING = ['learning'] as const;
const PAIRINGS = ['pairings'] as const;
const ITEM = ['item'] as const;
const OUTFIT = ['outfit'] as const;
const STYLE = ['style'] as const;
const INSPO = ['inspo'] as const;
const TRY_ON = ['try-on'] as const;
const WEAR_STATS = ['wear-stats'] as const;
const WEAR_HISTORY = ['wear-history'] as const;

export const queryKeys = {
  authConfig: ['auth-config'] as const,
  authUser: ['auth-user'] as const,
  userProfile: ['user-profile'] as const,
  features: ['features'] as const,
  weather: ['weather'] as const,
  forecast: (days: number) => ['forecast', days] as const,
  preferences: ['preferences'] as const,
  serverDefaults: ['server-defaults'] as const,
  family: ['family'] as const,

  items: {
    all: ITEMS,
    list: (filters: ItemFilter, page: number, pageSize: number) =>
      [...ITEMS, filters, page, pageSize] as const,
  },
  item: (itemId: string) => [...ITEM, itemId] as const,
  everyItem: ITEM,
  itemTypes: ['item-types'] as const,
  doubtfulTags: ['doubtful-tags'] as const,
  colorDistribution: ['color-distribution'] as const,
  taggingProgress: ['tagging-progress'] as const,
  washHistory: (itemId: string) => ['wash-history', itemId] as const,
  garmentDetection: (itemId: string) => ['garment-detection', itemId] as const,
  wearStats: {
    all: WEAR_STATS,
    item: (itemId: string) => [...WEAR_STATS, itemId] as const,
  },
  wearHistory: {
    all: WEAR_HISTORY,
    item: (itemId: string) => [...WEAR_HISTORY, itemId] as const,
    list: (itemId: string, limit: number) => [...WEAR_HISTORY, itemId, limit] as const,
  },

  outfits: {
    all: OUTFITS,
    list: (filters: OutfitFilters, page: number, pageSize: number) =>
      [...OUTFITS, filters, page, pageSize] as const,
    infinite: (filters: OutfitFilters, pageSize: number) =>
      [...OUTFITS, 'infinite', filters, pageSize] as const,
  },
  outfit: (outfitId: string) => [...OUTFIT, outfitId] as const,
  // Not under outfit: refreshing that after a swap would ask about the piece that just left.
  pieceOptions: (outfitId: string, itemId: string) =>
    ['piece-options', outfitId, itemId] as const,
  everyOutfit: OUTFIT,
  calendarOutfits: {
    all: CALENDAR_OUTFITS,
    month: (year: number, month: number, filters: OutfitFilters) =>
      [...CALENDAR_OUTFITS, year, month, filters] as const,
  },
  pendingOutfits: {
    all: PENDING_OUTFITS,
    list: (limit: number, dateTo: string) => [...PENDING_OUTFITS, limit, dateTo] as const,
  },
  // Not under outfits: the updaters there would take it for a page of the list.
  todaysSuggestions: ['todays-suggestions'] as const,
  familyOutfits: {
    all: FAMILY_OUTFITS,
    list: (memberId: string | undefined, page: number, pageSize: number) =>
      [...FAMILY_OUTFITS, memberId, page, pageSize] as const,
  },
  familyRatings: (outfitId: string) => ['familyRatings', outfitId] as const,

  analytics: {
    all: ANALYTICS,
    summary: (days: number) => [...ANALYTICS, days] as const,
  },
  learning: {
    all: LEARNING,
    dislikes: [...LEARNING, 'dislikes'] as const,
    itemPairs: (itemId: string, limit: number) =>
      [...LEARNING, 'item-pairs', itemId, limit] as const,
  },
  style: {
    all: STYLE,
    colors: [...STYLE, 'colors'] as const,
    review: [...STYLE, 'wardrobe-review'] as const,
    declutter: [...STYLE, 'declutter'] as const,
    check: (items: string[], occasion: string | null) =>
      [...STYLE, 'check', items, occasion] as const,
  },
  inspo: {
    all: INSPO,
    looks: [...INSPO, 'looks'] as const,
    look: (lookId: string) => [...INSPO, 'look', lookId] as const,
    wishlist: [...INSPO, 'wishlist'] as const,
  },
  tryOn: {
    all: TRY_ON,
    photo: [...TRY_ON, 'photo'] as const,
    picture: (outfitId: string) => [...TRY_ON, 'picture', outfitId] as const,
    shop: [...TRY_ON, 'shop'] as const,
    newLooks: [...TRY_ON, 'new-looks'] as const,
    improved: (outfitId: string) => [...TRY_ON, 'improved', outfitId] as const,
    ironingOverview: [...TRY_ON, 'ironing-overview'] as const,
    ironing: (itemId: string) => [...TRY_ON, 'ironing', itemId] as const,
  },
  pairings: {
    all: PAIRINGS,
    list: (pageSize: number, filters: PairingFilters) =>
      [...PAIRINGS, 'list', pageSize, filters] as const,
    forItem: (itemId: string) => [...PAIRINGS, 'item', itemId] as const,
    forItemPage: (itemId: string, page: number, pageSize: number) =>
      [...PAIRINGS, 'item', itemId, page, pageSize] as const,
  },

  notificationSettings: ['notification-settings'] as const,
  ntfyDefaults: ['ntfy-defaults'] as const,
  schedules: ['schedules'] as const,
  notificationHistory: (limit: number) => ['notification-history', limit] as const,
};
