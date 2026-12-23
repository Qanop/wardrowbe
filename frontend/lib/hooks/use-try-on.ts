'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useFeatures } from '@/lib/hooks/use-features';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { postPhoto } from '@/lib/hooks/use-style';

export interface TryOnPicture {
  status: 'none' | 'working' | 'ready' | 'failed';
  /** Also set while a new picture is made or after it failed: the last good one. */
  image_url: string | null;
  error_code: string | null;
}

/** The same names as in the backend. "photo" keeps the pose of the user's photo. */
export const TRY_ON_POSES = ['photo', 'pocket', 'hips', 'walking', 'sitting', 'back'] as const;
export type TryOnPose = (typeof TRY_ON_POSES)[number];

const POLL_MS = 4000;

/** Unlike the AI pages this is off by default, so an unknown answer counts as off. */
export function useTryOnEnabled(): boolean {
  return useFeatures().data?.try_on === true;
}

export function useTryOnPhoto() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.tryOn.photo,
    queryFn: () => api.get<{ image_url: string | null }>('/try-on/photo'),
    enabled: status !== 'loading',
  });
}

export function useTryOnPicture(outfitId: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.tryOn.picture(outfitId),
    queryFn: () => api.get<TryOnPicture>(`/try-on/outfits/${outfitId}`),
    enabled: status !== 'loading',
    refetchInterval: (query) => (query.state.data?.status === 'working' ? POLL_MS : false),
  });
}

function useTryOnMutation<V, T>(mutationFn: (variables: V) => Promise<T>) {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: (variables: V) => {
      applySessionToken(session);
      return mutationFn(variables);
    },
    // A refused request can also mean that this page is out of date.
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.tryOn.all }),
  });
}

/** Only call this once the user has confirmed that the photo shows them and that they are 18. */
export function useSetTryOnPhoto() {
  const { data: session } = useSession();
  return useTryOnMutation((image: File) =>
    postPhoto<{ image_url: string }>('/try-on/photo', image, session, { own_adult_photo: 'true' })
  );
}

export function useDeleteTryOnPhoto() {
  return useTryOnMutation((_: void) => api.delete<void>('/try-on/photo'));
}

export function useMakeTryOnPicture(outfitId: string) {
  return useTryOnMutation((pose: TryOnPose) =>
    api.post<TryOnPicture>(`/try-on/outfits/${outfitId}`, { pose })
  );
}

export function useDeleteTryOnPicture(outfitId: string) {
  return useTryOnMutation((_: void) => api.delete<void>(`/try-on/outfits/${outfitId}`));
}
