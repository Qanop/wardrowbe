'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { ITEM_ROLE } from '@/lib/generated/garment-vocabulary';
import { invalidatePrimaryImageQueries } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { TRY_ON_POLL_MS, type TryOnPicture, useTryOnMutation } from '@/lib/hooks/use-try-on';
import type { Item } from '@/lib/types';

/** A smooth, neatly laid out version of an item's photo. */
export interface IronedVersion extends TryOnPicture {
  id: string;
}

interface IronedVersions {
  versions: IronedVersion[];
}

/** The same rule as in the backend: everything made of cloth. */
export function canBeIroned(type: string): boolean {
  const role = ITEM_ROLE[type];
  return type === 'scarf' || (role !== 'footwear' && role !== 'accessory');
}

export function useIronedVersions(itemId: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.tryOn.ironing(itemId),
    queryFn: () => api.get<IronedVersions>(`/items/${itemId}/ironing`),
    enabled: status !== 'loading',
    refetchInterval: (query) =>
      query.state.data?.versions.some((version) => version.status === 'working')
        ? TRY_ON_POLL_MS
        : false,
  });
}

/** Three versions, in place of the last three. */
export function useIronItem(itemId: string) {
  return useTryOnMutation((_: void) => api.post<IronedVersions>(`/items/${itemId}/ironing`));
}

export function useDeleteIronedVersions(itemId: string) {
  return useTryOnMutation((_: void) => api.delete<void>(`/items/${itemId}/ironing`));
}

/** Show this version as the item's photo. The photo it replaces can be restored. */
export function useTakeIronedVersion(itemId: string) {
  const queryClient = useQueryClient();
  return useTryOnMutation(async (versionId: string) => {
    const item = await api.post<Item>(`/items/${itemId}/ironing/${versionId}/use`);
    invalidatePrimaryImageQueries(queryClient, itemId);
    return item;
  });
}
