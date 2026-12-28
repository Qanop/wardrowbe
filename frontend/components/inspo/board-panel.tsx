'use client';

import { useRef } from 'react';
import { ImagePlus, Loader2 } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { MoreLooksButton } from '@/components/inspo/new-looks';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { ACCEPTED_IMAGE_INPUT } from '@/lib/image-types';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import {
  useInspoLooks,
  useLooksBeingRead,
  useReadLook,
  useSaveLook,
  type InspoLookSummary,
} from '@/lib/hooks/use-inspo';
import { formatDate } from '@/lib/utils';

interface BoardPanelProps {
  onOpen: (lookId: string) => void;
}

export function BoardPanel({ onOpen }: BoardPanelProps) {
  const t = useTranslations('inspo');
  const tc = useTranslations('common');
  const locale = useLocale();
  const aiUiEnabled = useAiUiEnabled();
  const { data, isError } = useInspoLooks();
  const saveLook = useSaveLook();
  const readLook = useReadLook();
  const beingRead = useLooksBeingRead();
  const input = useRef<HTMLInputElement>(null);

  const save = (photo: File) =>
    saveLook.mutate(photo, {
      onSuccess: (look) => {
        onOpen(look.id);
        if (aiUiEnabled) readLook.mutate(look.id);
      },
    });

  const progress = (look: InspoLookSummary) => {
    if (beingRead.includes(look.id)) return t('reading');
    if (look.garment_count === null) return t('notRead');
    return t('ownedCount', { owned: look.owned_count, total: look.garment_count });
  };

  let body;
  if (isError) {
    body = <p className="text-sm text-muted-foreground">{t('loadError')}</p>;
  } else if (!data) {
    body = <Skeleton className="h-96 w-full" />;
  } else if (data.looks.length === 0) {
    body = <p className="py-12 text-center text-sm text-muted-foreground">{t('empty')}</p>;
  } else {
    body = (
      <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
        {data.looks.map((look) => (
          <li key={look.id}>
            <button
              type="button"
              onClick={() => onOpen(look.id)}
              className="block w-full space-y-2 rounded-lg text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={look.image_url}
                alt={t('savedOn', { date: formatDate(look.created_at, locale, { dateStyle: 'long' }) })}
                loading="lazy"
                className="aspect-[3/4] w-full rounded-lg border bg-muted object-cover"
              />
              {look.style && (
                <span className="block text-sm font-medium">{t(`newLooks.styles.${look.style}`)}</span>
              )}
              <span className="block text-sm text-muted-foreground">{progress(look)}</span>
            </button>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button disabled={saveLook.isPending} onClick={() => input.current?.click()}>
          {saveLook.isPending ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <ImagePlus className="mr-2 h-4 w-4" aria-hidden="true" />
          )}
          {saveLook.isPending ? tc('saving') : t('addPhoto')}
        </Button>
        <MoreLooksButton />
        <input
          ref={input}
          type="file"
          accept={ACCEPTED_IMAGE_INPUT}
          aria-label={t('addPhoto')}
          className="hidden"
          onChange={(event) => {
            const photo = event.target.files?.[0];
            if (photo) save(photo);
            // Lets the same file be picked again.
            event.target.value = '';
          }}
        />
        <p className="text-xs text-muted-foreground">{t('photoPrivacy')}</p>
      </div>
      {body}
    </div>
  );
}
