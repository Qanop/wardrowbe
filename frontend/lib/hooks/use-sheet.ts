'use client';

import { useEffect } from 'react';
import { useQueries } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { ApiError, api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useInfiniteOutfits } from '@/lib/hooks/use-outfits';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { plannedOutfits } from '@/lib/outfits/sheet';
import { MAX_PAGE_SIZE } from '@/lib/pagination';
import type { Item } from '@/lib/types';

/** The outfits planned from one day to another. Every page is read, because the replaced
 *  suggestions of those days are in the list too and could push a planned outfit off page one. */
export function usePlannedOutfits(from: string, to: string) {
  const { data, isPending, isError, hasNextPage, isFetchingNextPage, fetchNextPage, refetch } =
    useInfiniteOutfits({ date_from: from, date_to: to, is_pairing: false }, MAX_PAGE_SIZE);

  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage && !isError) fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, isError, fetchNextPage]);

  return {
    outfits: plannedOutfits(data?.pages.flatMap((page) => page.outfits) ?? []),
    isPending: isPending || (hasNextPage && !isError),
    // A failed refresh keeps the outfits already loaded, so the list still works offline.
    isError: isError && (!data || hasNextPage),
    refetch,
  };
}

/** One request per piece, because the item list cannot be filtered by id. A piece that was
 *  deleted or archived since it was picked is left out. */
export function usePickedItems(ids: string[]) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQueries({
    queries: ids.map((id) => ({
      queryKey: queryKeys.item(id),
      queryFn: () => api.get<Item>(`/items/${id}`),
      enabled: status !== 'loading',
      meta: { toastsOwnErrors: true },
    })),
    combine: (results) => ({
      items: results.flatMap(({ data }) => (data && !data.is_archived ? [data] : [])),
      isPending: results.some((result) => result.isPending),
      isError: results.some(
        ({ data, error }) => !data && error && !(error instanceof ApiError && error.status === 404),
      ),
      refetch: () => results.forEach((result) => result.refetch()),
    }),
  });
}
