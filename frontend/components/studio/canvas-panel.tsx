'use client';

import Image from 'next/image';
import { Lock, Unlock, X } from 'lucide-react';

import { useRoleLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';
import { cn } from '@/lib/utils';
import type { StudioItem } from '@/lib/studio/editor-state';
import { useTranslations } from 'next-intl';

interface CanvasPanelProps {
  items: StudioItem[];
  onRemove: (itemId: string) => void;
  /** Pieces that a shuffle may replace. The others show a closed lock. */
  unlocked: ReadonlySet<string>;
  onToggleLock: (itemId: string) => void;
}

export function CanvasPanel({ items, onRemove, unlocked, onToggleLock }: CanvasPanelProps) {
  const typeLabel = useTypeLabel();
  const t = useTranslations('outfits.canvas');
  const roleName = useRoleLabel();
  const roleLabel = (type: string) => {
    const role = ITEM_ROLE[type];
    return role ? roleName(role) : typeLabel(type);
  };
  if (items.length === 0) {
    return (
      <div className="min-h-[240px] rounded-lg border-2 border-dashed border-muted-foreground/30 bg-muted/20 flex items-center justify-center p-6">
        <p className="text-sm text-muted-foreground text-center">
          {t('empty')}
        </p>
      </div>
    );
  }

  return (
    <div className="rounded-lg border bg-muted/10 p-4">
      <div className="flex flex-wrap gap-6">
        {items.map((item) => (
          <div key={item.id} className="relative w-24 shrink-0">
            <button
              type="button"
              onClick={() => onRemove(item.id)}
              className={cn(
                'absolute -top-2 -right-2 z-10 rounded-full bg-destructive text-destructive-foreground',
                'p-1 shadow-md hover:bg-destructive/90 focus:outline-none focus:ring-2 focus:ring-destructive/50'
              )}
              aria-label={t('removeItem', { name: item.name || typeLabel(item.type) })}
            >
              <X className="h-3 w-3" />
            </button>
            <button
              type="button"
              onClick={() => onToggleLock(item.id)}
              className={cn(
                'absolute -top-2 -left-2 z-10 rounded-full border p-1 shadow-md focus:outline-none focus:ring-2 focus:ring-ring',
                unlocked.has(item.id)
                  ? 'bg-background text-muted-foreground'
                  : 'bg-primary text-primary-foreground'
              )}
              aria-pressed={!unlocked.has(item.id)}
              aria-label={t('lockItem', { name: item.name || typeLabel(item.type) })}
            >
              {unlocked.has(item.id) ? (
                <Unlock className="h-3 w-3" aria-hidden="true" />
              ) : (
                <Lock className="h-3 w-3" aria-hidden="true" />
              )}
            </button>
            <div className="aspect-square rounded-lg overflow-hidden border-2 border-primary/50 bg-background">
              {item.thumbnail_url || item.image_url ? (
                <Image
                  src={(item.thumbnail_url || item.image_url)!}
                  alt={item.name || typeLabel(item.type)}
                  width={96}
                  height={96}
                  className="object-contain w-full h-full"
                />
              ) : (
                <div className="w-full h-full flex items-center justify-center">
                  <span className="text-xs text-muted-foreground">
                    {typeLabel(item.type)}
                  </span>
                </div>
              )}
            </div>
            <p className="text-[10px] text-center text-muted-foreground mt-1 truncate capitalize">
              {roleLabel(item.type)}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
