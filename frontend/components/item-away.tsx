'use client';

import { useId, useState, type FormEvent } from 'react';
import { MapPinOff, Undo2 } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useSetItemAway } from '@/lib/hooks/use-items';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { AWAY_REASONS, type AwayReason, type Item } from '@/lib/types';
import { formatDate } from '@/lib/utils';

/** `today` is the user's date as YYYY-MM-DD. The day a piece is back, it counts as available. */
export function isAway(item: Item, today: string): boolean {
  return Boolean(item.away_reason) && (!item.away_until || item.away_until > today);
}

function dayAfter(date: string): string {
  const next = new Date(`${date}T00:00:00Z`);
  next.setUTCDate(next.getUTCDate() + 1);
  return next.toISOString().slice(0, 10);
}

export function AwayButton({ item, today }: { item: Item; today: string }) {
  const t = useTranslations('wardrobe.away');
  const tc = useTranslations('common');
  const typeLabel = useTypeLabel();
  const setAway = useSetItemAway();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<AwayReason>('lent');
  const [until, setUntil] = useState('');

  if (!open) {
    return (
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
        <MapPinOff className="mr-2 h-4 w-4" aria-hidden="true" />
        {t('action')}
      </Button>
    );
  }

  const save = (event: FormEvent) => {
    event.preventDefault();
    setAway.mutate(
      { id: item.id, away: { reason, until: until || null } },
      {
        onSuccess: () => {
          toast.success(t('done', { name: item.name || typeLabel(item.type) }));
          setOpen(false);
        },
      }
    );
  };

  return (
    <form onSubmit={save} className="flex w-full flex-wrap items-end gap-3 rounded-lg border p-3">
      <div className="space-y-1.5">
        <Label htmlFor={`${id}-reason`}>{t('why')}</Label>
        <Select value={reason} onValueChange={(value) => setReason(value as AwayReason)}>
          <SelectTrigger id={`${id}-reason`} className="w-44">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {AWAY_REASONS.map((value) => (
              <SelectItem key={value} value={value}>
                {t(`reasons.${value}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`${id}-until`}>{t('until')}</Label>
        <Input
          id={`${id}-until`}
          type="date"
          min={dayAfter(today)}
          value={until}
          onChange={(event) => setUntil(event.target.value)}
          className="w-auto"
        />
      </div>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={setAway.isPending}>
          {tc('save')}
        </Button>
        <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(false)}>
          {tc('cancel')}
        </Button>
      </div>
    </form>
  );
}

export function AwayNotice({ item }: { item: Item }) {
  const t = useTranslations('wardrobe.away');
  const locale = useLocale();
  const typeLabel = useTypeLabel();
  const setAway = useSetItemAway();
  const reason = t(`reasons.${item.away_reason as AwayReason}`);

  const bringBack = () =>
    setAway.mutate(
      { id: item.id, away: null },
      { onSuccess: () => toast.success(t('returned', { name: item.name || typeLabel(item.type) })) }
    );

  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-muted/50 p-3 text-sm">
      <p>
        {item.away_until
          ? t('noticeUntil', { reason, date: formatDate(item.away_until, locale) })
          : t('notice', { reason })}
      </p>
      <Button variant="outline" size="sm" onClick={bringBack} disabled={setAway.isPending}>
        <Undo2 className="mr-2 h-4 w-4" aria-hidden="true" />
        {t('back')}
      </Button>
    </div>
  );
}
