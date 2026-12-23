'use client';

import { useState } from 'react';
import Image from 'next/image';
import { Shirt, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useOccasionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { DismissReason, Outfit } from '@/lib/hooks/use-outfits';
import { cn } from '@/lib/utils';

type DismissedOutfit = Pick<Outfit, 'id' | 'occasion' | 'items'>;

interface DismissOutfitDialogProps {
  outfit: DismissedOutfit | null;
  onClose: () => void;
  onDismiss: (reason: DismissReason) => void;
  isPending?: boolean;
}

export function DismissOutfitDialog({ outfit, onClose, onDismiss, isPending }: DismissOutfitDialogProps) {
  return (
    <Dialog open={!!outfit} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md max-h-[90vh] overflow-y-auto">
        {outfit && (
          <DismissForm key={outfit.id} outfit={outfit} onDismiss={onDismiss} isPending={isPending} />
        )}
      </DialogContent>
    </Dialog>
  );
}

function DismissForm({
  outfit,
  onDismiss,
  isPending,
}: {
  outfit: DismissedOutfit;
  onDismiss: (reason: DismissReason) => void;
  isPending?: boolean;
}) {
  const t = useTranslations('outfits.dismissDialog');
  const typeLabel = useTypeLabel();
  const occasionLabel = useOccasionLabel();
  const [picked, setPicked] = useState<string[]>([]);

  const toggle = (id: string) =>
    setPicked((ids) => (ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]));

  const effect =
    picked.length === 0 ? t('effectNone') : picked.length === 1 ? t('effectPiece') : t('effectClash');

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('title')}</DialogTitle>
        <DialogDescription>{t('description')}</DialogDescription>
      </DialogHeader>

      <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
        {outfit.items.map((item) => {
          const isPicked = picked.includes(item.id);
          const label = item.name || typeLabel(item.type);
          return (
            <button
              key={item.id}
              type="button"
              aria-pressed={isPicked}
              onClick={() => toggle(item.id)}
              className={cn(
                'rounded-lg border-2 p-1 text-left transition-colors',
                isPicked ? 'border-destructive bg-destructive/10' : 'border-transparent hover:border-muted-foreground/40',
              )}
            >
              <span className="relative block aspect-square overflow-hidden rounded bg-muted">
                {item.thumbnail_url ? (
                  <Image src={item.thumbnail_url} alt="" fill className="object-cover" sizes="112px" />
                ) : (
                  <span className="flex h-full w-full items-center justify-center">
                    <Shirt className="h-6 w-6 text-muted-foreground" />
                  </span>
                )}
                {isPicked && (
                  <span className="absolute right-1 top-1 rounded-full bg-destructive p-0.5 text-destructive-foreground">
                    <X className="h-3 w-3" />
                  </span>
                )}
              </span>
              <span className="mt-1 block truncate text-xs">{label}</span>
            </button>
          );
        })}
      </div>

      <p className="text-sm text-muted-foreground" aria-live="polite">
        {effect}
      </p>

      {picked.length === 0 && (
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={isPending}
            onClick={() => onDismiss({ reason: 'not_today' })}
          >
            {t('notToday')}
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={isPending}
            onClick={() => onDismiss({ reason: 'occasion' })}
          >
            {t('wrongOccasion', { occasion: occasionLabel(outfit.occasion) })}
          </Button>
        </div>
      )}

      <DialogFooter>
        <Button
          variant="destructive"
          disabled={isPending}
          onClick={() => onDismiss(picked.length > 0 ? { item_ids: picked } : {})}
        >
          {t('confirm')}
        </Button>
      </DialogFooter>
    </>
  );
}
