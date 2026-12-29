import type { Outfit, OutfitStatus } from '@/lib/types';
import { isOutfitWorn } from '@/lib/outfits/outfit-response';

const DROPPED_STATUSES: readonly OutfitStatus[] = ['rejected', 'skipped', 'expired'];

function rank(outfit: Outfit): number {
  if (isOutfitWorn(outfit)) return 2;
  return outfit.status === 'accepted' ? 1 : 0;
}

/** The outfits of each day, the one to show first: a worn one, else an accepted one, else the
 *  newest. The planner on the server picks a day's outfit in the same order. */
export function outfitsByDay(outfits: Outfit[]): Map<string, Outfit[]> {
  const byDay = new Map<string, Outfit[]>();
  for (const outfit of outfits) {
    const day = outfit.scheduled_for;
    if (!day || (DROPPED_STATUSES.includes(outfit.status) && !isOutfitWorn(outfit))) continue;
    // Those wait on the suggestions page, and are not planned until one is chosen.
    if (outfit.morning && outfit.status === 'pending') continue;
    byDay.set(day, [...(byDay.get(day) ?? []), outfit]);
  }
  byDay.forEach((sameDay) =>
    sameDay.sort((a, b) => rank(b) - rank(a) || b.created_at.localeCompare(a.created_at)),
  );
  return byDay;
}
