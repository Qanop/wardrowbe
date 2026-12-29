'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { postPhoto, type StyleItem } from '@/lib/hooks/use-style';

export interface TryOnPicture {
  status: 'none' | 'working' | 'ready' | 'failed';
  /** Also set while a new picture is made or after it failed: the last good one. */
  image_url: string | null;
  error_code: string | null;
}

/** What the improved picture adds to the outfit. */
export interface OutfitChanges {
  owned: StyleItem[];
  /** Accessories the user could buy. */
  ideas: { type: string; color: string }[];
  wear: string | null;
  pose: TryOnPose;
}

export interface ImprovedPicture extends TryOnPicture {
  changes: OutfitChanges | null;
}

/** The same names as in the backend. "photo" keeps the pose of the user's photo. */
export const TRY_ON_POSES = ['photo', 'pocket', 'hips', 'walking', 'sitting', 'back'] as const;
export type TryOnPose = (typeof TRY_ON_POSES)[number];

export const TRY_ON_POLL_MS = 4000;

interface TryOnPhoto {
  /** Whether a ComfyUI is connected, by the user or by whoever runs the server. */
  enabled: boolean;
  image_url: string | null;
}

export function useTryOnPhoto() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.tryOn.photo,
    queryFn: () => api.get<TryOnPhoto>('/try-on/photo'),
    enabled: status !== 'loading',
  });
}

function usePolledPicture<T extends TryOnPicture>(
  queryKey: readonly string[],
  path: string,
  wanted = true,
) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey,
    queryFn: () => api.get<T>(path),
    enabled: wanted && status !== 'loading',
    refetchInterval: (query) => (query.state.data?.status === 'working' ? TRY_ON_POLL_MS : false),
  });
}

export function useTryOnPicture(outfitId: string, wanted = true) {
  return usePolledPicture<TryOnPicture>(
    queryKeys.tryOn.picture(outfitId),
    `/try-on/outfits/${outfitId}`,
    wanted
  );
}

export function useImprovedPicture(outfitId: string) {
  return usePolledPicture<ImprovedPicture>(
    queryKeys.tryOn.improved(outfitId),
    `/try-on/outfits/${outfitId}/improved`
  );
}

export function useTryOnMutation<V, T>(mutationFn: (variables: V) => Promise<T>) {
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
    postPhoto<TryOnPhoto>('/try-on/photo', image, session, { own_adult_photo: 'true' })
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

/** Each call gives another random idea. */
export function useImproveOutfit(outfitId: string) {
  return useTryOnMutation((_: void) =>
    api.post<ImprovedPicture>(`/try-on/outfits/${outfitId}/improved`)
  );
}

export function useDeleteImprovedPicture(outfitId: string) {
  return useTryOnMutation((_: void) => api.delete<void>(`/try-on/outfits/${outfitId}/improved`));
}
