'use client';

import { X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { GarmentLabel, useGarmentName } from '@/components/inspo/garment-label';
import { StyleItems } from '@/components/style/style-items';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Skeleton } from '@/components/ui/skeleton';
import {
  useRemoveWish,
  useSetWishDone,
  useWishlist,
  type WishlistItem,
} from '@/lib/hooks/use-inspo';
import { cn } from '@/lib/utils';

interface WishlistPanelProps {
  onOpen: (lookId: string) => void;
}

function Wish({ wish, onOpen }: { wish: WishlistItem } & WishlistPanelProps) {
  const t = useTranslations('inspo.wishlist');
  const garmentName = useGarmentName();
  const setDone = useSetWishDone();
  const remove = useRemoveWish();
  const piece = garmentName(wish);
  const lookId = wish.look_id;

  return (
    <li className="flex items-start gap-3 rounded-lg border p-3">
      <Checkbox
        className="mt-0.5"
        checked={wish.done}
        disabled={setDone.isPending}
        aria-label={t('done', { piece })}
        onCheckedChange={(checked) => setDone.mutate({ id: wish.id, done: checked === true })}
      />
      <div className="min-w-0 flex-1 space-y-2">
        <div className={cn(wish.done && 'line-through opacity-60')}>
          <GarmentLabel garment={wish} />
        </div>
        {!!wish.outfit_total && (
          <p className="text-xs text-muted-foreground">
            {t('newOutfits', { count: wish.outfit_total })}
          </p>
        )}
        {!wish.done && wish.matches.length > 0 && (
          <>
            <p className="text-xs text-muted-foreground">{t('ownNow')}</p>
            <StyleItems items={wish.matches} label={`${piece}: ${t('ownNow')}`} />
          </>
        )}
        {lookId && (
          <Button variant="link" size="sm" className="h-auto p-0" onClick={() => onOpen(lookId)}>
            {t('showLook')}
          </Button>
        )}
      </div>
      <Button
        variant="ghost"
        size="icon"
        className="h-8 w-8 shrink-0"
        disabled={remove.isPending}
        aria-label={t('remove', { piece })}
        onClick={() => remove.mutate(wish.id)}
      >
        <X className="h-4 w-4" aria-hidden="true" />
      </Button>
    </li>
  );
}

export function WishlistPanel({ onOpen }: WishlistPanelProps) {
  const t = useTranslations('inspo');
  const { data, isError } = useWishlist();

  if (isError) return <p className="text-sm text-muted-foreground">{t('loadError')}</p>;
  if (!data) return <Skeleton className="h-64 w-full" />;
  if (data.items.length === 0) {
    return (
      <p className="py-12 text-center text-sm text-muted-foreground">{t('wishlist.empty')}</p>
    );
  }
  return (
    <div className="max-w-2xl space-y-4">
      <p className="text-sm text-muted-foreground">{t('wishlist.description')}</p>
      <ul className="space-y-2">
        {data.items.map((wish) => (
          <Wish key={wish.id} wish={wish} onOpen={onOpen} />
        ))}
      </ul>
    </div>
  );
}
