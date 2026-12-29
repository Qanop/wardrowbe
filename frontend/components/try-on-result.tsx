'use client';

import Image from 'next/image';
import { Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { type FullPhotoSource, OpensFullPhoto } from '@/components/full-photo';
import { AnalysisFailureReason } from '@/components/analysis-failure-reason';
import type { TryOnPicture } from '@/lib/hooks/use-try-on';

/** The last good picture, and how the one being made is doing. */
export function TryOnResult({ picture, alt, among }: {
  picture: TryOnPicture;
  alt: string;
  /** The other pictures on the page, to go through on the full screen. */
  among?: FullPhotoSource[];
}) {
  const t = useTranslations('outfits.tryOn');

  return (
    <>
      {picture.image_url && (
        <OpensFullPhoto
          url={picture.image_url}
          alt={alt}
          among={among}
          className="relative block w-full max-w-sm aspect-[3/4] rounded-lg overflow-hidden border bg-muted cursor-zoom-in"
        >
          <Image
            src={picture.image_url}
            alt={alt}
            fill
            className="object-contain"
            sizes="(max-width: 640px) 100vw, 384px"
          />
        </OpensFullPhoto>
      )}
      {picture.image_url && <p className="text-xs text-muted-foreground">{t('generated')}</p>}
      <div role="status">
        {picture.status === 'working' && (
          <p className="flex items-center text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 mr-2 shrink-0 animate-spin" />
            {t('working')}
          </p>
        )}
        {picture.status === 'failed' && (
          <AnalysisFailureReason
            code={picture.error_code}
            fallback={t('failed')}
            className="text-sm text-destructive"
          />
        )}
      </div>
    </>
  );
}
