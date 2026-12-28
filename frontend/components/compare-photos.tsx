'use client';

import { type PointerEvent, useState } from 'react';
import Image from 'next/image';
import { Check, Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { useBackCloses } from '@/lib/hooks/use-back-closes';

const ZOOM = 3;

interface Photo {
  url: string;
  label: string;
}

/** Two photos next to each other on the full screen. Zooming shows the same spot of both. */
export function ComparePhotos({ original, others, shown, onShow, onUse, busy, onClose }: {
  original: Photo;
  others: (Photo & { id: string; useLabel?: string })[];
  shown: string;
  onShow?: (id: string) => void;
  /** Left out when there is nothing to choose. */
  onUse?: (id: string) => void;
  busy?: boolean;
  onClose: () => void;
}) {
  const t = useTranslations('wardrobe.ironing');
  useBackCloses(true, onClose);
  const [zoomed, setZoomed] = useState(false);
  const [spot, setSpot] = useState('50% 50%');
  const other = others.find((photo) => photo.id === shown);

  const look = (event: PointerEvent<HTMLElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - box.left) / box.width) * 100;
    const y = ((event.clientY - box.top) / box.height) * 100;
    setSpot(`${Math.min(100, Math.max(0, x))}% ${Math.min(100, Math.max(0, y))}%`);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="flex flex-col gap-3 w-screen max-w-none h-[100dvh] max-h-none rounded-none sm:rounded-none p-4">
        <DialogTitle className="text-base pr-8">{t('compare')}</DialogTitle>
        <DialogDescription className="text-xs">{t('zoomHint')}</DialogDescription>
        <div className="flex-1 min-h-0 flex flex-col sm:flex-row gap-3">
          {[original, ...(other ? [other] : [])].map((photo) => (
            <figure key={photo.label} className="flex-1 min-h-0 min-w-0 flex flex-col gap-1">
              <button
                type="button"
                aria-label={t('enlarge', { label: photo.label })}
                aria-pressed={zoomed}
                className={`relative flex-1 min-h-0 overflow-hidden rounded-lg border bg-white ${
                  zoomed ? 'cursor-zoom-out touch-none' : 'cursor-zoom-in'
                }`}
                onPointerDown={look}
                onPointerMove={zoomed ? look : undefined}
                onClick={() => setZoomed(!zoomed)}
              >
                <Image
                  src={photo.url}
                  alt=""
                  fill
                  draggable={false}
                  className="object-contain"
                  // The full size, so that zooming in shows the weave and not the scaling.
                  sizes="2400px"
                  style={zoomed ? { transform: `scale(${ZOOM})`, transformOrigin: spot } : undefined}
                />
              </button>
              <figcaption className="text-sm text-center">{photo.label}</figcaption>
            </figure>
          ))}
        </div>
        <div className="flex flex-wrap items-center justify-center gap-2">
          {others.length > 1 &&
            others.map((photo) => (
              <Button
                key={photo.id}
                size="sm"
                variant={photo.id === shown ? 'secondary' : 'outline'}
                aria-pressed={photo.id === shown}
                onClick={() => onShow?.(photo.id)}
              >
                {photo.label}
              </Button>
            ))}
          {other && onUse && (
            <Button
              size="sm"
              className="sm:ml-4"
              aria-label={other.useLabel}
              disabled={busy}
              onClick={() => onUse(other.id)}
            >
              {busy ? (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" aria-hidden="true" />
              ) : (
                <Check className="h-4 w-4 mr-2" aria-hidden="true" />
              )}
              {t('use')}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
