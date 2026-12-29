'use client';

import Link from 'next/link';
import { Loader2, Shuffle, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { StyleItems } from '@/components/style/style-items';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useChangePiece, usePieceOptions } from '@/lib/hooks/use-outfits';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Outfit, OutfitItem } from '@/lib/types';

// "Pick for me" takes one of the best, so that asking again brings another.
const BEST = 5;

interface ChangePieceProps {
  outfit: Outfit;
  piece: OutfitItem;
  onClose: () => void;
}

/** Swaps one piece of an outfit or takes it out, while the others stay. */
export function ChangePiece({ outfit, piece, onClose }: ChangePieceProps) {
  const t = useTranslations('plan.piece');
  const typeLabel = useTypeLabel();
  const { data: options, isError } = usePieceOptions(outfit.id, piece.id);
  const change = useChangePiece();
  const name = piece.name || typeLabel(piece.type);

  const free = options?.filter(({ planned }) => !planned) ?? [];
  const planned = options?.filter((option) => option.planned) ?? [];
  // The shared error handler tells the user why it failed, and the window stays for another try.
  const replaceWith = (id: string | null) => {
    if (change.isPending) return;
    change.mutate({ outfitId: outfit.id, itemId: piece.id, replaceWith: id }, { onSuccess: onClose });
  };
  const pickForMe = () => {
    const best = (free.length > 0 ? free : planned).slice(0, BEST);
    replaceWith(best[Math.floor(Math.random() * best.length)].id);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t('title', { piece: name })}</DialogTitle>
          <DialogDescription>{t('description')}</DialogDescription>
        </DialogHeader>

        <div className="flex flex-wrap gap-2">
          <Button onClick={pickForMe} disabled={!options?.length || change.isPending}>
            {change.isPending ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <Shuffle className="mr-2 h-4 w-4" aria-hidden="true" />
            )}
            {t('pick')}
          </Button>
          {outfit.items.length > 1 && (
            <Button variant="outline" onClick={() => replaceWith(null)} disabled={change.isPending}>
              <X className="mr-2 h-4 w-4" aria-hidden="true" />
              {t('takeOut')}
            </Button>
          )}
          <Button variant="ghost" asChild>
            <Link href={`/dashboard/wardrobe?item=${piece.id}`}>{t('details')}</Link>
          </Button>
        </div>

        {!options && !isError && (
          <Loader2 className="mx-auto h-6 w-6 animate-spin text-muted-foreground" aria-hidden="true" />
        )}
        {options?.length === 0 && <p className="text-sm text-muted-foreground">{t('none')}</p>}
        {free.length > 0 && (
          <StyleItems items={free} label={t('free')} onPick={({ id }) => replaceWith(id)} />
        )}
        {planned.length > 0 && (
          <section className="space-y-3">
            <h3 className="text-sm font-medium">{t('planned')}</h3>
            <StyleItems items={planned} label={t('planned')} onPick={({ id }) => replaceWith(id)} />
          </section>
        )}
      </DialogContent>
    </Dialog>
  );
}
