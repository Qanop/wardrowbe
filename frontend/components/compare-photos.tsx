'use client';

import { type PointerEvent, useState } from 'react';
import Image from 'next/image';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';

const ZOOM = 3;

interface Photo {
  url: string;
  label: string;
}

/** Two photos next to each other on the full screen. Zooming shows the same spot of both. */
export function ComparePhotos({ original, others, shown, onShow, onClose }: {
  original: Photo;
  others: (Photo & { id: string })[];
  shown: string;
  onShow: (id: string) => void;
  onClose: () => void;
}) {
  const t = useTranslations('wardrobe.ironing');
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
        {others.length > 1 && (
          <div className="flex flex-wrap justify-center gap-2">
            {others.map((photo) => (
              <Button
                key={photo.id}
                size="sm"
                variant={photo.id === shown ? 'default' : 'outline'}
                aria-pressed={photo.id === shown}
                onClick={() => onShow(photo.id)}
              >
                {photo.label}
              </Button>
            ))}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
