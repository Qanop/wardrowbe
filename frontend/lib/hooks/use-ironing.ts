'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import type { BulkBatchResponse } from '@/lib/bulk-batches';
import { ITEM_ROLE } from '@/lib/generated/garment-vocabulary';
import { invalidatePrimaryImageQueries } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import { type BulkOperationParams, drainBulkAction } from '@/lib/hooks/use-items';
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
    refetchOnMount: 'always',
    refetchInterval: (query) =>
      query.state.data?.versions.some((version) => version.status === 'working')
        ? TRY_ON_POLL_MS
        : false,
  });
}

export type IroningState = 'working' | 'ready' | 'failed';

const OVERVIEW_POLL_MS = 15_000;

/** The items that are being ironed or have versions to choose from. */
export function useIroningOverview() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.tryOn.ironingOverview,
    queryFn: () => api.get<{ items: Record<string, IroningState> }>('/ironing'),
    enabled: status !== 'loading',
    refetchInterval: (query) =>
      Object.values(query.state.data?.items ?? {}).includes('working') ? OVERVIEW_POLL_MS : false,
  });
}

interface BulkIronResponse extends BulkBatchResponse {
  queued: number;
  /** Being ironed already, or with versions that wait for a choice. */
  skipped: number;
  /** Not made of cloth, or without a photo. */
  unsuitable: number;
  failed: number;
}

export function useBulkIronItems() {
  return useTryOnMutation((params: BulkOperationParams) =>
    drainBulkAction<BulkIronResponse>('/ironing/bulk', params, [
      'queued',
      'skipped',
      'unsuitable',
      'failed',
    ])
  );
}

/** The same limit as in the backend. */
export const MAX_CORRECTIONS_LENGTH = 300;

/** What was wrong with the last versions, and the colour picked from the photo (#rrggbb). */
export interface IroningWishes {
  corrections?: string;
  color?: string;
  fixes?: IroningFix[];
}

export type IroningFix =
  | 'no_collar'
  | 'short_sleeves'
  | 'long_sleeves'
  | 'loose'
  | 'tight'
  | 'longer'
  | 'shorter'
  | 'not_sweatpants'
  | 'synthetic'
  | 'wool'
  | 'flat'
  | 'side_buttons'
  | 'no_pocket'
  | 'pocket';

const FABRICS: IroningFix[] = ['synthetic', 'wool', 'flat'];

/** What can be tapped for a garment. Only one of each group can be true. */
export function ironingFixes(type: string): IroningFix[][] {
  const role = ITEM_ROLE[type];
  const shape: IroningFix[][] =
    role === 'bottom' || role === 'legwear'
      ? type === 'skirt' ? [] : [['not_sweatpants']]
      : [['short_sleeves', 'long_sleeves'], ['no_collar']];
  return [...shape, ['loose', 'tight'], ['longer', 'shorter'], FABRICS, ['side_buttons'], ['no_pocket', 'pocket']];
}

/** Three versions, in place of the last three. */
export function useIronItem(itemId: string) {
  return useTryOnMutation((wishes: IroningWishes | undefined) =>
    api.post<IronedVersions>(
      `/items/${itemId}/ironing`,
      wishes?.corrections || wishes?.color || wishes?.fixes?.length ? wishes : undefined
    )
  );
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
