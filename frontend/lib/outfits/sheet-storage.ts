import { isSheetRange } from '@/lib/outfits/sheet';
import { addDays } from '@/lib/utils';

const PLAN_DAYS = 7;

export interface PackingExtra {
  text: string;
  packed: boolean;
}

export interface SheetState {
  source: 'plan' | 'pick';
  from: string;
  to: string;
  picked: string[];
  title: string;
  description: string;
  packed: string[];
  extras: PackingExtra[];
}

const storageKey = (userId: string) => `cheat_sheet_v1:${userId}`;

function newSheet(today: string): SheetState {
  return {
    source: 'plan',
    from: today,
    to: addDays(today, PLAN_DAYS - 1),
    picked: [],
    title: '',
    description: '',
    packed: [],
    extras: [],
  };
}

export function saveSheet(userId: string, state: SheetState): void {
  try {
    window.localStorage.setItem(storageKey(userId), JSON.stringify(state));
  } catch {
    // localStorage full or disabled
  }
}

export function loadSheet(userId: string, today: string): SheetState {
  const fresh = newSheet(today);
  try {
    const raw = window.localStorage.getItem(storageKey(userId));
    const stored = raw ? (JSON.parse(raw) as SheetState) : null;
    if (!stored || !Array.isArray(stored.picked)) return fresh;
    if (isSheetRange(stored.from, stored.to) && stored.to >= today) return stored;
    const moved = { ...stored, from: fresh.from, to: fresh.to };
    if (stored.source === 'pick') return moved;
    // The planned days are over, so the next trip starts unpacked and without the old title.
    return {
      ...moved,
      title: '',
      description: '',
      packed: [],
      extras: stored.extras.map((extra) => ({ ...extra, packed: false })),
    };
  } catch {
    return fresh;
  }
}
