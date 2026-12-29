'use client';

import Link from 'next/link';
import { Sparkles, Upload } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { TryOnResult } from '@/components/try-on-result';
import { Button } from '@/components/ui/button';
import { useMakeTryOnPicture, useTryOnPhoto, useTryOnPicture } from '@/lib/hooks/use-try-on';

function Picture({ outfitId, name }: { outfitId: string; name: string }) {
  const t = useTranslations('outfits.tryOn');
  const { data: picture } = useTryOnPicture(outfitId);
  const make = useMakeTryOnPicture(outfitId);
  if (!picture) return null;
  const label = t(picture.image_url ? 'again' : 'title');

  return (
    <div className="min-w-0 flex-1 space-y-2">
      <TryOnResult picture={picture} alt={`${name}: ${t('pictureAlt')}`} />
      {picture.status !== 'working' && (
        <Button
          variant="outline"
          size="sm"
          aria-label={`${label}: ${name}`}
          disabled={make.isPending}
          onClick={() => make.mutate('photo')}
        >
          <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
          {label}
        </Button>
      )}
    </div>
  );
}

/** The user in one of several outfits on a page. The outfit's own page has the poses.
 *  Shows nothing until a ComfyUI server is connected. */
export function SeeOnMe({ outfitId, name }: { outfitId: string; name: string }) {
  const t = useTranslations('outfits.tryOn');
  const { data: photo } = useTryOnPhoto();
  if (!photo?.enabled) return null;
  if (photo.image_url) return <Picture outfitId={outfitId} name={name} />;

  return (
    <Button variant="outline" size="sm" asChild>
      <Link href="/dashboard/settings" aria-label={`${t('title')}: ${t('addPhoto')}`}>
        <Upload className="mr-2 h-4 w-4" aria-hidden="true" />
        {t('addPhoto')}
      </Link>
    </Button>
  );
}

/** Whether the outfit's picture is there to put its items next to. */
export function useHasPictureOnMe(outfitId: string): boolean {
  const { data: photo } = useTryOnPhoto();
  const { data: picture } = useTryOnPicture(outfitId, !!photo?.enabled && !!photo.image_url);
  return !!photo?.enabled && !!photo.image_url && !!picture?.image_url;
}
