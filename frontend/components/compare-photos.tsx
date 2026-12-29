'use client';

import { Check, Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { useZoom, ZoomablePhoto } from '@/components/zoomable-photo';
import { useBackCloses } from '@/lib/hooks/use-back-closes';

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
  const zoom = useZoom();
  const other = others.find((photo) => photo.id === shown);

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="flex flex-col gap-3 w-screen max-w-none h-[100dvh] max-h-none rounded-none sm:rounded-none p-4">
        <DialogTitle className="text-base pr-8">{t('compare')}</DialogTitle>
        <DialogDescription className="text-xs">{t('zoomHint')}</DialogDescription>
        <div className="flex-1 min-h-0 flex flex-col sm:flex-row gap-3">
          {[original, ...(other ? [other] : [])].map((photo) => (
            <figure key={photo.label} className="flex-1 min-h-0 min-w-0 flex flex-col gap-1">
              <ZoomablePhoto
                url={photo.url}
                label={t('enlarge', { label: photo.label })}
                zoom={zoom}
                className="border bg-white"
              />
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
