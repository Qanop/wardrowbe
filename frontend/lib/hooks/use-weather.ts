'use client';

import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { CurrentWeather, ForecastDay } from '@/lib/types';
import { queryKeys } from '@/lib/hooks/query-keys';
import { WEATHER_STALE_TIME } from '@/lib/hooks/query-timing';

export function useWeather() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.weather,
    queryFn: () => api.get<CurrentWeather>('/weather/current'),
    enabled: status !== 'loading',
    staleTime: WEATHER_STALE_TIME,
    retry: false, // Don't retry if location not set
  });
}

export function useForecast(days: number) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.forecast(days),
    queryFn: () =>
      api.get<{ forecast: ForecastDay[] }>('/weather/forecast', { params: { days: String(days) } }),
    select: (data) => data.forecast,
    enabled: status !== 'loading',
    staleTime: WEATHER_STALE_TIME,
    retry: false,
    // The page explains a missing location or forecast in place.
    meta: { toastsOwnErrors: true },
  });
}
