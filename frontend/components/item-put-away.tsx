'use client';

import { Archive, ArchiveRestore } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { useArchiveItem, useRestoreItem } from '@/lib/hooks/use-items';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item } from '@/lib/types';
import { formatDate } from '@/lib/utils';

export function PutAwayButton({ item, onDone }: { item: Item; onDone: () => void }) {
  const t = useTranslations('wardrobe.putAway');
  const typeLabel = useTypeLabel();
  const archive = useArchiveItem();

  const putAway = () =>
    archive.mutate(
      { id: item.id },
      {
        onSuccess: () => {
          toast.success(t('done', { name: item.name || typeLabel(item.type) }));
          onDone();
        },
      }
    );

  return (
    <Button variant="ghost" size="sm" onClick={putAway} disabled={archive.isPending}>
      <Archive className="mr-2 h-4 w-4" aria-hidden="true" />
      {t('action')}
    </Button>
  );
}

export function PutAwayNotice({ item }: { item: Item }) {
  const t = useTranslations('wardrobe.putAway');
  const locale = useLocale();
  const typeLabel = useTypeLabel();
  const restore = useRestoreItem();
  const reason = item.archive_reason;

  const bringBack = () =>
    restore.mutate(item.id, {
      onSuccess: () => toast.success(t('restored', { name: item.name || typeLabel(item.type) })),
    });

  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-muted/50 p-3 text-sm">
      <p>
        {t('since', { date: formatDate(item.archived_at ?? item.updated_at, locale) })}
        {(reason === 'sell' || reason === 'donate') && ` (${t(reason)})`}
      </p>
      <Button variant="outline" size="sm" onClick={bringBack} disabled={restore.isPending}>
        <ArchiveRestore className="mr-2 h-4 w-4" aria-hidden="true" />
        {t('restore')}
      </Button>
    </div>
  );
}
