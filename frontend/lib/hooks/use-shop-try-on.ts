'use client';

import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { Piece } from '@/lib/hooks/use-inspo';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { postPhoto, type StyleItem } from '@/lib/hooks/use-style';
import { TRY_ON_POLL_MS, type TryOnPicture, useTryOnMutation } from '@/lib/hooks/use-try-on';

/** The user in a piece from a shop. */
export interface ShopPicture extends TryOnPicture {
  id: string;
  piece: { type: string; color: string; pattern: string | null };
  /** Their own items worn with it. */
  items: StyleItem[];
  shop_url: string;
}

interface ShopPictures {
  pictures: ShopPicture[];
}

export function useShopPictures(enabled: boolean) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.tryOn.shop,
    queryFn: () => api.get<ShopPictures>('/try-on/shop'),
    enabled: enabled && status !== 'loading',
    refetchInterval: (query) =>
      query.state.data?.pictures.some((picture) => picture.status === 'working')
        ? TRY_ON_POLL_MS
        : false,
  });
}

export function useTryOnShopPiece() {
  const { data: session } = useSession();
  return useTryOnMutation(
    ({ photo, piece, itemIds }: { photo: File; piece: Piece; itemIds: string[] }) =>
      postPhoto<ShopPictures>('/try-on/shop', photo, session, {
        type: piece.type,
        color: piece.color,
        ...(piece.pattern ? { pattern: piece.pattern } : {}),
        item_ids: itemIds,
      })
  );
}

export function useMakeShopPictureAgain(id: string) {
  return useTryOnMutation((_: void) => api.post<void>(`/try-on/shop/${id}/again`));
}

export function useDeleteShopPicture(id: string) {
  return useTryOnMutation((_: void) => api.delete<void>(`/try-on/shop/${id}`));
}
