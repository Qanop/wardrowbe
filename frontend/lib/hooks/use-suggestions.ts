'use client';

import { useCallback, useMemo, useSyncExternalStore } from 'react';
import {
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { DismissReason } from '@/lib/hooks/use-outfits';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { useUserToday } from '@/lib/hooks/use-user';
import type { Outfit, SuggestRequest } from '@/lib/types';

const VIEW_KEY = 'suggest-view';
const MAKE_KEY = ['make-suggestions'] as const;

/** What the page was showing, so that it is still there after a visit to another one. */
interface SuggestView {
  /** The form rather than the outfits that are ready. */
  asking: boolean;
  occasion: string | null;
  /** The item the outfits of an occasion were built around. */
  baseItems: Record<string, string>;
}

const EMPTY_VIEW: SuggestView = { asking: false, occasion: null, baseItems: {} };
const listeners = new Set<() => void>();
// Used when the browser refuses to store anything.
let unstored: string | null = null;

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function storedView(): string | null {
  try {
    return window.sessionStorage.getItem(VIEW_KEY);
  } catch {
    return unstored;
  }
}

function parseView(stored: string | null, day: string): SuggestView {
  try {
    const { day: storedDay, ...view } = JSON.parse(stored ?? '{}');
    return storedDay === day ? { ...EMPTY_VIEW, ...view } : EMPTY_VIEW;
  } catch {
    return EMPTY_VIEW;
  }
}

function storeView(day: string, change: Partial<SuggestView>) {
  const view = JSON.stringify({ ...parseView(storedView(), day), ...change, day });
  unstored = view;
  try {
    window.sessionStorage.setItem(VIEW_KEY, view);
  } catch {
    // Private browsing or a full storage: kept until the page is loaded again.
  }
  listeners.forEach((listener) => listener());
}

export function useSuggestView() {
  const today = useUserToday();
  const stored = useSyncExternalStore(subscribe, storedView, () => null);
  const day = today();
  const view = useMemo(() => parseView(stored, day), [stored, day]);
  const setView = useCallback((change: Partial<SuggestView>) => storeView(today(), change), [today]);
  return [view, setView] as const;
}

/** Today's outfits that wait for an answer: made in the morning or asked for since. */
export function useTodaysSuggestions() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.todaysSuggestions,
    queryFn: () => api.get<Outfit[]>('/outfits/suggestions/today'),
    enabled: status !== 'loading',
    refetchOnMount: 'always',
  });
}

async function changeSuggestions(
  queryClient: QueryClient,
  change: (outfits: Outfit[]) => Outfit[],
) {
  // An answer that is already on its way does not know about the change.
  await queryClient.cancelQueries({ queryKey: queryKeys.todaysSuggestions });
  queryClient.setQueryData<Outfit[]>(queryKeys.todaysSuggestions, (old = []) => change(old));
}

/** Outfits nobody chose would otherwise wait forever. Skipped rather than rejected: rejecting
 *  would keep their items, which the chosen outfit mostly shares, out of today's suggestions. */
async function skip(outfits: Outfit[]) {
  await Promise.allSettled(outfits.map((outfit) => api.post(`/outfits/${outfit.id}/skip`)));
}

/** Goes on when the user leaves the page. The new outfits take the place of the occasion's old ones. */
export function useMakeSuggestions() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  const [, setView] = useSuggestView();

  const { mutate } = useMutation({
    mutationKey: MAKE_KEY,
    meta: { toastsOwnErrors: true },
    mutationFn: ({ request }: { request: SuggestRequest; baseItems: Record<string, string> }) => {
      applySessionToken(session);
      return api.post<Outfit[]>('/outfits/suggest-options', request);
    },
    onSuccess: async (made, { request, baseItems }) => {
      const { occasion } = request;
      const old = (queryClient.getQueryData<Outfit[]>(queryKeys.todaysSuggestions) ?? []).filter(
        (outfit) => outfit.occasion === occasion && !made.some(({ id }) => id === outfit.id),
      );
      await changeSuggestions(queryClient, (outfits) => [
        ...outfits.filter((outfit) => outfit.occasion !== occasion),
        ...made,
      ]);
      setView({ asking: false, occasion, baseItems });
      await skip(old);
      invalidateOutfitCaches(queryClient);
    },
  });
  // Read from the cache, since the request may have been started by an earlier visit to the page.
  const last = useMutationState({
    filters: { mutationKey: MAKE_KEY },
    select: ({ state }) => ({ status: state.status, error: state.error }),
  }).at(-1);

  return {
    make: mutate,
    isMaking: last?.status === 'pending',
    error: last?.status === 'error' ? last.error : null,
  };
}

/** The other outfits for the same occasion are no longer needed. */
export function useAcceptSuggestion() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ outfit, others }: { outfit: Outfit; others: Outfit[] }) => {
      applySessionToken(session);
      await api.post(`/outfits/${outfit.id}/accept`);
      await skip(others);
    },
    onSuccess: async (_, { outfit, others }) => {
      const done = new Set([outfit, ...others].map(({ id }) => id));
      await changeSuggestions(queryClient, (outfits) => outfits.filter(({ id }) => !done.has(id)));
      invalidateOutfitCaches(queryClient, outfit.id);
    },
  });
}

export function useDismissSuggestion() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: ({ outfit, reason }: { outfit: Outfit; reason: DismissReason }) => {
      applySessionToken(session);
      return api.post(`/outfits/${outfit.id}/reject`, reason);
    },
    onSuccess: async (_, { outfit }) => {
      await changeSuggestions(queryClient, (outfits) => outfits.filter(({ id }) => id !== outfit.id));
      invalidateOutfitCaches(queryClient, outfit.id);
    },
  });
}
