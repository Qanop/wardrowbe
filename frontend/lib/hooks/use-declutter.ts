'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { invalidateItemCaches } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { StyleItem } from '@/lib/hooks/use-style';

export interface DeclutterItem extends StyleItem {
  medium_url: string | null;
  brand: string | null;
  material: string | null;
  size: string | null;
  purchase_price: number | null;
  cost_per_wear: number | null;
  added_on: string;
  reason: string;
  group_total: number;
}

export interface DeclutterList {
  keep_days: number;
  items: DeclutterItem[];
}

export type StoredDecision = 'keep' | 'sell' | 'donate';

export function useDeclutterList() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.style.declutter,
    queryFn: () => api.get<DeclutterList>('/style/declutter'),
    enabled: status !== 'loading',
    refetchOnMount: 'always',
  });
}

/** Stores a decision about an item, or takes it back. Settles once the list is up to date. */
export function useDeclutterDecision() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({
      id,
      decision,
      undo = false,
    }: {
      id: string;
      decision: StoredDecision;
      undo?: boolean;
    }) => {
      applySessionToken(session);
      if (decision === 'keep') {
        const path = `/style/declutter/${id}/keep`;
        await (undo ? api.delete(path) : api.put(path));
      } else if (undo) {
        await api.post(`/items/${id}/restore`);
      } else {
        await api.post(`/items/${id}/archive`, { reason: decision });
      }
    },
    onSuccess: (_, { id }) => {
      invalidateItemCaches(queryClient, id);
      return queryClient.invalidateQueries({ queryKey: queryKeys.style.all });
    },
  });
}
