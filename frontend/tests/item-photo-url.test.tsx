import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { NextIntlClientProvider } from 'next-intl';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { ItemDetailDialog } from '@/components/item-detail-dialog';
import { api } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { Item } from '@/lib/types';
import { emptyApiGet } from './api-mocks';

vi.unmock('next-intl');
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}));
vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));

function catalog(namespace: string) {
  return JSON.parse(readFileSync(resolve(__dirname, '..', 'messages', 'en', `${namespace}.json`), 'utf8'));
}
const itemDetail = catalog('wardrobe').itemDetail;

const OLD_URL = '/api/v1/images/u1/old.jpg?expires=1&sig=a';
const NEW_URL = '/api/v1/images/u1/new.jpg?expires=2&sig=b';

const item = {
  id: 'i1',
  type: 'shirt',
  status: 'ready',
  processing_kind: null,
  tags: { colors: ['navy'], style: [], season: [] },
  images: [],
  image_url: OLD_URL,
  thumbnail_url: '/api/v1/images/u1/old_thumb.jpg?expires=1&sig=a',
  original_image_path: 'u1/backup.jpg',
  original_image_url: '/api/v1/images/u1/backup.jpg?expires=1&sig=c',
  wear_count: 0,
  wears_since_wash: 0,
  effective_wash_interval: 3,
} as unknown as Item;

function renderDialog(preferences?: object) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  client.setQueryData(queryKeys.features, {
    background_removal: true,
    max_upload_size_mb: 20,
    ai_ui_enabled: true,
  });
  if (preferences) client.setQueryData(queryKeys.preferences, preferences);
  const messages = Object.fromEntries(['wardrobe', 'constants', 'common', 'errors'].map((ns) => [ns, catalog(ns)]));
  const dialog = (props: Partial<Item>) => (
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={messages} onError={() => {}}>
        <ItemDetailDialog item={{ ...item, ...props } as Item} open onOpenChange={() => {}} />
      </NextIntlClientProvider>
    </QueryClientProvider>
  );
  const view = render(dialog({}));
  return { rerender: (next: Partial<Item>) => view.rerender(dialog(next)) };
}

function mainPhotoSrc() {
  const src = screen.getByAltText('Shirt').getAttribute('src') ?? '';
  return src.startsWith('/_next/image') ? new URL(src, 'http://local').searchParams.get('url') : src;
}

beforeEach(() => {
  vi.mocked(api.get).mockReset();
  vi.mocked(api.get).mockImplementation(emptyApiGet);
  vi.mocked(api.post).mockReset();
  vi.mocked(api.post).mockResolvedValue({ ...item, image_url: NEW_URL });
  vi.mocked(toast.success).mockClear();
});

describe('item dialog photo URL after a photo change', () => {
  it.each([
    ['rotate', () => screen.getByTitle(itemDetail.titles.rotateRight), itemDetail.actions.imageRotated],
    ['restore', () => screen.getByTitle(itemDetail.titles.undoBackgroundRemoval), itemDetail.actions.originalRestored],
  ])('never asks for the old photo again after a %s', async (_name, button, done) => {
    const { rerender } = renderDialog();
    expect(mainPhotoSrc()).toBe(OLD_URL);

    fireEvent.click(button());
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(done));

    expect(mainPhotoSrc()).toBe(OLD_URL);
    rerender({ image_url: NEW_URL });
    expect(mainPhotoSrc()).toBe(NEW_URL);
  });
});

describe('the original photo', () => {
  it('stays hidden unless the setting is on', () => {
    renderDialog({ show_original_photo: false });
    expect(screen.queryByAltText(itemDetail.view.originalPhoto)).toBeNull();
  });

  it('is shown below the current photo with the setting on', () => {
    renderDialog({ show_original_photo: true });
    expect(screen.getByAltText(itemDetail.view.originalPhoto)).toHaveAttribute(
      'src',
      expect.stringContaining('backup.jpg'),
    );
  });

  it('opens next to the current photo when tapped', async () => {
    renderDialog({ show_original_photo: true });
    fireEvent.click(screen.getByRole('button', { name: itemDetail.view.comparePhotos }));
    expect(await screen.findByText(itemDetail.view.currentPhoto)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: catalog('wardrobe').ironing.use })).toBeNull();
  });

  it('is not shown for a photo that was never changed', () => {
    const { rerender } = renderDialog({ show_original_photo: true });
    rerender({ original_image_path: null, original_image_url: null });
    expect(screen.queryByAltText(itemDetail.view.originalPhoto)).toBeNull();
  });
});
