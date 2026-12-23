'use client';

import { Shuffle } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { useDescribeError } from '@/lib/errors';
import { useShuffleOutfit } from '@/lib/hooks/use-style';
import type { StudioItem } from '@/lib/studio/editor-state';

interface ShuffleButtonProps {
  items: StudioItem[];
  unlocked: ReadonlySet<string>;
  occasion: string | null;
  onShuffled: (items: StudioItem[]) => void;
}

/** Puts together a random outfit from the wardrobe, around the locked pieces. */
export function ShuffleButton({ items, unlocked, occasion, onShuffled }: ShuffleButtonProps) {
  const t = useTranslations('outfits.canvas');
  const describeError = useDescribeError();
  const shuffle = useShuffleOutfit();

  const run = async () => {
    const shown = new Map(items.map((item) => [item.id, item]));
    try {
      const outfit = await shuffle.mutateAsync({
        locked: items.filter((item) => !unlocked.has(item.id)).map((item) => item.id),
        shown: items.map((item) => item.id),
        occasion: occasion ?? undefined,
      });
      if (outfit.items.length === shown.size && outfit.items.every((item) => shown.has(item.id))) {
        toast.info(t('noOther'));
        return;
      }
      onShuffled(
        outfit.items.map(
          (item) =>
            shown.get(item.id) ?? {
              id: item.id,
              type: item.type,
              name: item.name,
              thumbnail_url: item.thumbnail_url,
              primary_color: item.primary_color,
            }
        )
      );
    } catch (error) {
      toast.error(describeError(error, t('shuffleFailed')));
    }
  };

  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
      <Button variant="outline" size="sm" onClick={run} disabled={shuffle.isPending}>
        <Shuffle className="h-4 w-4 mr-2" aria-hidden="true" />
        {t('shuffle')}
      </Button>
      <p className="text-xs text-muted-foreground">{t('shuffleHint')}</p>
    </div>
  );
}
