'use client';

import { type KeyboardEvent, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { useZoom, ZoomablePhoto } from '@/components/zoomable-photo';
import { useBackCloses } from '@/lib/hooks/use-back-closes';

export interface FullPhotoSource {
  url: string;
  alt: string;
}

/** One photo on the full screen, with the arrows and arrow keys going to the others. */
function FullPhoto({ photos, first, onClose }: {
  photos: FullPhotoSource[];
  first: number;
  onClose: () => void;
}) {
  const t = useTranslations('outfits.tryOn');
  const tc = useTranslations('common');
  useBackCloses(true, onClose);
  const [index, setIndex] = useState(first);
  const zoom = useZoom();
  const { url, alt } = photos[Math.min(index, photos.length - 1)];
  const several = photos.length > 1;

  const go = (step: number) => {
    zoom.setZoomed(false);
    setIndex((index + step + photos.length) % photos.length);
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (!several) return;
    if (event.key === 'ArrowLeft') go(-1);
    if (event.key === 'ArrowRight') go(1);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className="flex h-[100dvh] max-h-none w-screen max-w-none flex-col gap-3 rounded-none p-4 sm:rounded-none"
        onKeyDown={onKeyDown}
      >
        <DialogTitle className="pr-8 text-base">{alt}</DialogTitle>
        <DialogDescription className="text-xs">{t('zoomHint')}</DialogDescription>
        <div className="relative flex min-h-0 flex-1">
          <ZoomablePhoto key={url} url={url} label={t('enlarge', { label: alt })} zoom={zoom} />
          {several && (
            <>
              <Button
                variant="secondary"
                size="icon"
                className="absolute left-2 top-1/2 -translate-y-1/2 rounded-full"
                aria-label={tc('previous')}
                onClick={() => go(-1)}
              >
                <ChevronLeft className="h-5 w-5" aria-hidden="true" />
              </Button>
              <Button
                variant="secondary"
                size="icon"
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full"
                aria-label={tc('next')}
                onClick={() => go(1)}
              >
                <ChevronRight className="h-5 w-5" aria-hidden="true" />
              </Button>
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** Makes the photo inside open on the full screen. `among` are the photos next to it on the page. */
export function OpensFullPhoto({ url, alt, among, className, children }: FullPhotoSource & {
  among?: FullPhotoSource[];
  className?: string;
  children: React.ReactNode;
}) {
  const t = useTranslations('outfits.tryOn');
  const [open, setOpen] = useState(false);
  const position = among?.findIndex((photo) => photo.url === url) ?? -1;

  return (
    <>
      <button
        type="button"
        aria-label={t('enlarge', { label: alt })}
        className={className}
        onClick={() => setOpen(true)}
      >
        {children}
      </button>
      {open && (
        <FullPhoto
          photos={among && position >= 0 ? among : [{ url, alt }]}
          first={Math.max(0, position)}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}
