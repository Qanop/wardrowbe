'use client';

import { useMutation, useMutationState, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { postPhoto, type MirrorGarment, type StyleItem } from '@/lib/hooks/use-style';

export interface InspoLookSummary {
  id: string;
  image_url: string;
  created_at: string;
  garment_count: number | null;
  owned_count: number;
}

export interface InspoGarment extends MirrorGarment {
  matches: StyleItem[];
  on_wishlist: boolean;
}

export interface InspoLook {
  id: string;
  image_url: string;
  created_at: string;
  garments: InspoGarment[] | null;
}

export interface WishlistItem extends MirrorGarment {
  id: string;
  look_id: string | null;
  done: boolean;
  matches: StyleItem[];
}

const READ_LOOK = ['read-inspo-look'];

// Matches depend on the whole wardrobe, which nearly every other page can change, so everything
// here is refetched on each visit rather than invalidated from every item mutation.
function useInspoQuery<T>(queryKey: readonly unknown[], path: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey,
    queryFn: () => api.get<T>(path),
    enabled: status !== 'loading',
    refetchOnMount: 'always',
  });
}

export function useInspoLooks() {
  return useInspoQuery<{ looks: InspoLookSummary[] }>(queryKeys.inspo.looks, '/inspo/looks');
}

export function useInspoLook(lookId: string) {
  return useInspoQuery<InspoLook>(queryKeys.inspo.look(lookId), `/inspo/looks/${lookId}`);
}

export function useWishlist() {
  return useInspoQuery<{ items: WishlistItem[] }>(queryKeys.inspo.wishlist, '/inspo/wishlist');
}

function useInspoMutation<V, T>(mutationFn: (variables: V) => Promise<T>, mutationKey?: string[]) {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationKey,
    mutationFn: (variables: V) => {
      applySessionToken(session);
      return mutationFn(variables);
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.inspo.all }),
  });
}

export function useSaveLook() {
  const { data: session } = useSession();
  return useInspoMutation((image: File) => postPhoto<InspoLook>('/inspo/looks', image, session));
}

export function useReadLook() {
  return useInspoMutation(
    (lookId: string) => api.post<InspoLook>(`/inspo/looks/${lookId}/read`),
    READ_LOOK
  );
}

/** The looks being read now, also when the reading was started before this page was opened. */
export function useLooksBeingRead(): string[] {
  return useMutationState({
    filters: { mutationKey: READ_LOOK, status: 'pending' },
    select: (mutation) => mutation.state.variables as string,
  });
}

export function useDeleteLook() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: (lookId: string) => {
      applySessionToken(session);
      return api.delete<void>(`/inspo/looks/${lookId}`);
    },
    // Not the deleted look's own query, which would answer 404 while its dialog closes.
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.inspo.looks });
      queryClient.invalidateQueries({ queryKey: queryKeys.inspo.wishlist });
    },
  });
}

export function useAddToWishlist() {
  return useInspoMutation((wish: { look_id: string; garment: number }) =>
    api.post<void>('/inspo/wishlist', wish)
  );
}

export function useSetWishDone() {
  return useInspoMutation(({ id, done }: { id: string; done: boolean }) =>
    api.patch<void>(`/inspo/wishlist/${id}`, { done })
  );
}

export function useRemoveWish() {
  return useInspoMutation((id: string) => api.delete<void>(`/inspo/wishlist/${id}`));
}
