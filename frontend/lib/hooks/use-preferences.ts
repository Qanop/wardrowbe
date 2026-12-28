'use client';

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable, applySessionToken } from '@/lib/hooks/use-session-token';
import { PictureServer, Preferences } from '@/lib/types';
import { queryKeys } from '@/lib/hooks/query-keys';
import { SLOW_STALE_TIME } from '@/lib/hooks/query-timing';

export function usePreferences() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.preferences,
    queryFn: () => api.get<Preferences>('/users/me/preferences'),
    enabled: status !== 'loading',
  });
}

export function useUpdatePreferences() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: (data: Partial<Preferences>) => {
      applySessionToken(session);
      return api.patch<Preferences>('/users/me/preferences', data);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.preferences });
      // The picture server decides whether try-on is there at all.
      queryClient.invalidateQueries({ queryKey: queryKeys.tryOn.all });
    },
  });
}

export function useResetPreferences() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: () => {
      applySessionToken(session);
      return api.post<Preferences>('/users/me/preferences/reset');
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.preferences });
      // The picture server decides whether try-on is there at all.
      queryClient.invalidateQueries({ queryKey: queryKeys.tryOn.all });
    },
  });
}

export function useSetItemExcluded() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: ({ itemId, excluded }: { itemId: string; excluded: boolean }) => {
      applySessionToken(session);
      const path = `/users/me/preferences/excluded-items/${itemId}`;
      return excluded
        ? api.post<{ excluded_item_ids: string[] }>(path)
        : api.delete<{ excluded_item_ids: string[] }>(path);
    },
    // Settled, so a lost response after a saved change still reconciles the switch.
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.preferences });
      queryClient.invalidateQueries({ queryKey: queryKeys.learning.all });
    },
  });
}

interface AITestResult {
  status: 'connected' | 'error';
  available_models?: string[];
  vision_models?: string[];
  text_models?: string[];
  error?: string;
  error_code?: string;
  params?: Record<string, string | number>;
}

export function useTestAIEndpoint() {
  const { data: session } = useSession();

  return useMutation({
    mutationFn: (url: string) => {
      applySessionToken(session);
      return api.post<AITestResult>('/users/me/preferences/test-ai-endpoint', { url });
    },
  });
}

export interface ServerDefaults {
  ai: { host: string; vision_model: string; text_model: string } | null;
  picture_server: string | null;
  /** Whether the server can wake the computer behind these settings. */
  can_wake?: boolean;
}

/** What the server uses for users who have set up nothing of their own. */
export function useServerDefaults() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.serverDefaults,
    queryFn: () => api.get<ServerDefaults>('/users/me/preferences/server-defaults'),
    enabled: status !== 'loading',
    staleTime: SLOW_STALE_TIME,
  });
}

export interface PictureServerTest {
  status: 'connected' | 'error';
  version?: string | null;
  devices?: string[];
  /** Nodes and model files the workflow needs and that computer does not have. */
  missing?: string[];
  error_code?: string;
}

const NOT_AWAKE_YET = ['COMFYUI_WAKING', 'COMFYUI_UNREACHABLE'];
const WAKE_TESTS = 5;
const WAKE_PAUSE_MS = 5_000;

/**
 * Without a server of the user's own, the server's default is tested. `wake` first wakes that
 * computer and then tests until it answers.
 */
export function useTestPictureServer() {
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async ({ server = null, wake = false }: {
      server?: PictureServer | null;
      wake?: boolean;
    }) => {
      applySessionToken(session);
      const test = () =>
        api.post<PictureServerTest>(
          '/users/me/preferences/test-picture-server',
          server ?? undefined
        );
      if (!wake) return test();
      for (let left = WAKE_TESTS; ; left--) {
        await api.post('/users/me/preferences/wake');
        const result = await test();
        if (left <= 1 || !NOT_AWAKE_YET.includes(result.error_code ?? '')) return result;
        await new Promise((done) => setTimeout(done, WAKE_PAUSE_MS));
      }
    },
    // The card shows the reason next to the button.
    meta: { toastsOwnErrors: true },
  });
}
