'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { TRY_ON_POLL_MS, type TryOnPicture, useTryOnMutation } from '@/lib/hooks/use-try-on';
import type { FeaturedOccasion } from '@/lib/types';

/** A picture of the user in a new style, in clothes they do not own. */
export interface NewLook extends TryOnPicture {
  id: string;
  day: string;
  style: string;
  pieces: { type: string; subtype: string | null; color: string; pattern: string }[];
  liked: boolean;
  /** Whether a copy of the picture is on the inspo board. */
  on_board: boolean;
}

/** What to look for. Nothing means all styles for the weather. */
export interface LooksWish {
  occasion?: FeaturedOccasion;
  style?: string;
}

interface NewLooks {
  /** Whether three looks are made every morning. */
  daily: boolean;
  /** The styles that can be asked for, by occasion. */
  choices: Record<FeaturedOccasion, string[]>;
  /** Newest first. */
  today: NewLook[];
  liked: NewLook[];
}

export function useNewLooks(enabled: boolean) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.tryOn.newLooks,
    queryFn: () => api.get<NewLooks>('/new-looks'),
    enabled: enabled && status !== 'loading',
    refetchInterval: (query) =>
      query.state.data?.today.some((look) => look.status === 'working') ? TRY_ON_POLL_MS : false,
  });
}

/** Three more looks for today. */
export function useMakeNewLooks() {
  return useTryOnMutation((wish: LooksWish) => api.post<NewLooks>('/new-looks', wish));
}

/** The copy on the board stays until it is deleted there. */
export function usePutNewLookOnBoard(lookId: string) {
  const queryClient = useQueryClient();
  const put = useTryOnMutation((_: void) => api.post<void>(`/new-looks/${lookId}/board`));
  return {
    ...put,
    mutate: () =>
      put.mutate(undefined, {
        onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.inspo.looks }),
      }),
  };
}

export function useSetDailyLooks() {
  return useTryOnMutation((enabled: boolean) => api.put<void>('/new-looks/daily', { enabled }));
}

export function useRetryNewLook(lookId: string) {
  return useTryOnMutation((_: void) => api.post<void>(`/new-looks/${lookId}/retry`));
}

/** Liked looks are kept, the others are deleted after a week. */
export function useLikeNewLook(lookId: string) {
  return useTryOnMutation((liked: boolean) => api.patch<void>(`/new-looks/${lookId}`, { liked }));
}
