'use client';

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Session } from 'next-auth';
import { useSession } from 'next-auth/react';
import { API_BASE_PATH, api, apiErrorFromBody, getAccessToken, networkErrorNow } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';

// The values match UNDERTONES, DEPTHS and CLARITIES in backend/app/services/color_season.py.
export const COLOR_TRAITS = {
  undertone: ['cool', 'neutral', 'warm'],
  depth: ['light', 'medium', 'deep'],
  clarity: ['soft', 'medium', 'bright'],
} as const;

export type ColorTrait = keyof typeof COLOR_TRAITS;
export type ColorTraits = { [K in ColorTrait]: (typeof COLOR_TRAITS)[K][number] };

export interface StyleItem {
  id: string;
  name: string | null;
  type: string;
  primary_color: string | null;
  wear_count: number;
  last_worn_at: string | null;
  thumbnail_url: string | null;
}

export interface StyleItemGroup {
  total: number;
  items: StyleItem[];
}

export interface ColorProfile {
  traits: ColorTraits;
  season: string;
  runner_up: string;
  palette: string[];
  best: string[];
  avoid: string[];
}

export interface StyleColors {
  profile: ColorProfile | null;
  best_items: StyleItemGroup;
  avoid_items: StyleItemGroup;
  neutral_total: number;
}

export interface MirrorGarment {
  type: string;
  color: string | null;
  pattern: string | null;
  formality: string | null;
  fit: string | null;
}

export interface MirrorFinding {
  code: string;
  tone: 'works' | 'improve';
  garments: number[];
  swaps: StyleItem[];
}

export interface MirrorResult {
  garments: MirrorGarment[];
  findings: MirrorFinding[];
  comment: string | null;
}

export interface WardrobeGap {
  code: string;
  severity: 'high' | 'medium' | 'low';
  regions: string[];
  occasion: string | null;
  season: string | null;
}

export interface RetireGroup extends StyleItemGroup {
  code: string;
}

export interface WardrobeReview {
  item_count: number;
  enough_items: boolean;
  /** False when too few wears are logged to say that a piece is not worn. */
  enough_wear_logged: boolean;
  gaps: WardrobeGap[];
  retire: RetireGroup[];
  missing_colors: string[];
}

export async function postPhoto<T>(
  path: string,
  image: File,
  session: Session | null,
  fields: Record<string, string | string[]> = {}
): Promise<T> {
  const body = new FormData();
  body.append('image', image);
  for (const [name, value] of Object.entries(fields)) {
    for (const one of [value].flat()) body.append(name, one);
  }

  const token = session?.accessToken || getAccessToken();
  const response = await fetch(`${API_BASE_PATH}${path}`, {
    method: 'POST',
    body,
    credentials: 'include',
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  }).catch(() => {
    throw networkErrorNow();
  });
  if (!response.ok) {
    throw apiErrorFromBody(response.status, await response.json().catch(() => ({})));
  }
  return response.json();
}

// Both reports read the whole wardrobe, which nearly every other page can change, so they are
// refetched on each visit rather than invalidated from every item mutation.
export function useStyleColors() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.style.colors,
    queryFn: () => api.get<StyleColors>('/style/colors'),
    enabled: status !== 'loading',
    refetchOnMount: 'always',
  });
}

export function useWardrobeReview() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.style.review,
    queryFn: () => api.get<WardrobeReview>('/style/wardrobe-review'),
    enabled: status !== 'loading',
    refetchOnMount: 'always',
  });
}

export function useSaveStyleColors() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (traits: ColorTraits | null) => {
      applySessionToken(session);
      if (traits === null) await api.delete('/style/colors');
      else await api.put('/style/colors', traits);
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.style.all }),
  });
}

export function useApplyStyleColors() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: () => {
      applySessionToken(session);
      return api.post<void>('/style/colors/apply');
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.preferences });
      queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
    },
  });
}

/** A random outfit from the user's own clothes around the locked pieces. */
export function useShuffleOutfit() {
  useSetTokenIfAvailable();
  return useMutation({
    mutationFn: (body: { locked: string[]; shown: string[]; occasion?: string }) =>
      api.post<{ items: StyleItem[] }>('/style/shuffle', body),
  });
}

/** The mirror's verdict on the user's own items, without a photo or AI. */
export function useStyleCheck(items: string[], occasion: string | null) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.style.check(items, occasion),
    queryFn: async () => {
      const { findings } = await api.post<{ findings: MirrorFinding[] }>('/style/check', {
        items,
        occasion: occasion ?? undefined,
      });
      // Findings point at positions in these items, which may have changed since.
      return { items, findings };
    },
    enabled: status !== 'loading' && items.length >= 2,
    // Keeps the panel from jumping while the next answer loads.
    placeholderData: keepPreviousData,
    retry: false,
    // Advice on the side: the outfit can be built and saved without it.
    meta: { toastsOwnErrors: true },
  });
}

/** Reviews a photo of an outfit. The server does not keep the photo. */
export function useOutfitMirror() {
  const { data: session } = useSession();

  return useMutation({
    mutationFn: ({ image, occasion }: { image: File; occasion: string | null }) =>
      postPhoto<MirrorResult>('/style/mirror', image, session, occasion ? { occasion } : {}),
  });
}
