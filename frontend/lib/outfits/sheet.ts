import { ITEM_ROLE, canonicalItemOrder } from '@/lib/studio/canonical-order';
import { outfitsByDay } from '@/lib/outfits/plan';
import type { Outfit } from '@/lib/types';
import { addDays } from '@/lib/utils';

export const MAX_SHEET_DAYS = 31;

export interface SheetPiece {
  id: string;
  name: string;
  photo: string | null;
}

/** Everything the sheet shows, already translated, so the page and the PNG cannot differ. */
export interface SheetContent {
  title: string;
  description: string;
  groups: { label: string; pieces: SheetPiece[] }[];
  outfitsLabel: string;
  outfits: { id: string; day: string; title: string; pieces: SheetPiece[] }[];
}

export function isSheetRange(from: string, to: string): boolean {
  return !!from && from <= to && to <= addDays(from, MAX_SHEET_DAYS - 1);
}

/** The outfit the Plan page shows for each day, earliest day first. */
export function plannedOutfits(outfits: Outfit[]): Outfit[] {
  return Array.from(outfitsByDay(outfits))
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([, sameDay]) => sameDay[0])
    .filter((outfit) => outfit.items.length > 0);
}

export function uniqueItems<T extends { id: string }>(items: T[]): T[] {
  return Array.from(new Map(items.map((item) => [item.id, item])).values());
}

/** Role is null for a type that has none, such as one stored before the vocabulary changed. */
export function groupByRole<T extends { id: string; type: string }>(
  items: T[],
): { role: string | null; items: T[] }[] {
  const groups = new Map<string | null, T[]>();
  for (const item of canonicalItemOrder(uniqueItems(items))) {
    const role = ITEM_ROLE[item.type] ?? null;
    groups.set(role, [...(groups.get(role) ?? []), item]);
  }
  return Array.from(groups, ([role, grouped]) => ({ role, items: grouped }));
}
