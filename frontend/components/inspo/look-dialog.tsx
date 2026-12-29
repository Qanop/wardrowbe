'use client';

import { useState } from 'react';
import { Check, Heart, Loader2, Sparkles, Trash2 } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { OpensFullPhoto } from '@/components/full-photo';
import { GarmentLabel, useGarmentName } from '@/components/inspo/garment-label';
import { StyleItems } from '@/components/style/style-items';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import {
  useAddToWishlist,
  useDeleteLook,
  useInspoLook,
  useLooksBeingRead,
  useReadLook,
  type InspoGarment,
  type InspoLook,
} from '@/lib/hooks/use-inspo';
import { useBackCloses } from '@/lib/hooks/use-back-closes';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import { formatDate } from '@/lib/utils';

function Garment({ lookId, position, garment }: { lookId: string; position: number; garment: InspoGarment }) {
  const t = useTranslations('inspo');
  const garmentName = useGarmentName();
  const addToWishlist = useAddToWishlist();
  const owned = garment.matches.length > 0;
  // A sweater also goes for a sweatshirt, but it is not the same thing.
  const same = garment.matches.some(
    (item) => item.type === garment.type && item.primary_color === garment.color,
  );
  const verdict = t(same ? 'youOwn' : owned ? 'buyCheck.similar' : 'missing');

  return (
    <li className="space-y-3 rounded-lg border p-3">
      <div className="space-y-1">
        <GarmentLabel garment={garment} />
        <p className="flex items-center gap-1 text-xs text-muted-foreground">
          {owned && <Check className="h-3.5 w-3.5 text-green-600" aria-hidden="true" />}
          {verdict}
        </p>
      </div>
      {owned && <StyleItems items={garment.matches} label={`${garmentName(garment)}: ${verdict}`} />}
      {garment.on_wishlist ? (
        <p className="flex items-center gap-1.5 text-sm">
          <Heart className="h-4 w-4 fill-current" aria-hidden="true" />
          {t('wished')}
        </p>
      ) : (
        !owned && (
          <Button
            variant="outline"
            size="sm"
            disabled={addToWishlist.isPending}
            onClick={() => addToWishlist.mutate({ look_id: lookId, garment: position })}
          >
            <Heart className="mr-2 h-4 w-4" aria-hidden="true" />
            {t('wish')}
          </Button>
        )
      )}
    </li>
  );
}

function Pieces({ look, reading }: { look: InspoLook; reading: boolean }) {
  const t = useTranslations('inspo');
  const aiUiEnabled = useAiUiEnabled();
  const readLook = useReadLook();

  if (look.garments) {
    return (
      <ul className="space-y-3">
        {look.garments.map((garment, position) => (
          <Garment key={position} lookId={look.id} position={position} garment={garment} />
        ))}
      </ul>
    );
  }
  if (aiUiEnabled === undefined) return <Skeleton className="h-24 w-full" />;
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground" role="status">
        {t(reading ? 'patience' : aiUiEnabled ? 'notReadHint' : 'notReadAiOff')}
      </p>
      {aiUiEnabled && (
        <Button disabled={reading} onClick={() => readLook.mutate(look.id)}>
          {reading ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
          ) : (
            <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
          )}
          {reading ? t('reading') : t('read')}
        </Button>
      )}
    </div>
  );
}

export function LookDialog({ lookId, onClose }: { lookId: string; onClose: () => void }) {
  const t = useTranslations('inspo');
  const tc = useTranslations('common');
  const locale = useLocale();
  const { data: look, isError } = useInspoLook(lookId);
  const reading = useLooksBeingRead().includes(lookId);
  const deleteLook = useDeleteLook();
  const [confirming, setConfirming] = useState(false);
  useBackCloses(true, onClose);
  const photoAlt = look?.style
    ? t('newLooks.pictureAlt', { style: t(`newLooks.styles.${look.style}`) })
    : t('photoAlt');

  return (
    <>
      <Dialog open onOpenChange={(open) => !open && onClose()}>
        <DialogContent className="max-h-[94dvh] overflow-y-auto sm:w-[80vw] sm:max-w-[1800px]">
          <DialogHeader>
            <DialogTitle>
              {look?.style ? t(`newLooks.styles.${look.style}`) : t('photoAlt')}
            </DialogTitle>
            <DialogDescription>
              {look && t('savedOn', { date: formatDate(look.created_at, locale, { dateStyle: 'long' }) })}
            </DialogDescription>
          </DialogHeader>
          {look ? (
            <div className="grid gap-6 md:grid-cols-[3fr_2fr]">
              <OpensFullPhoto
                url={look.image_url}
                alt={photoAlt}
                className="block w-full cursor-zoom-in self-start"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={look.image_url}
                  alt={photoAlt}
                  className="max-h-[78dvh] w-full rounded-lg bg-muted object-contain"
                />
              </OpensFullPhoto>
              <div className="space-y-6">
                <Pieces look={look} reading={reading} />
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-destructive"
                  disabled={reading || deleteLook.isPending}
                  onClick={() => setConfirming(true)}
                >
                  <Trash2 className="mr-2 h-4 w-4" aria-hidden="true" />
                  {t('deleteLook')}
                </Button>
              </div>
            </div>
          ) : isError ? (
            <p className="text-sm text-muted-foreground">{t('loadError')}</p>
          ) : (
            <Skeleton className="h-96 w-full" />
          )}
        </DialogContent>
      </Dialog>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('deleteTitle')}</AlertDialogTitle>
            <AlertDialogDescription>{t('deleteDescription')}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{tc('cancel')}</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => deleteLook.mutate(lookId, { onSuccess: onClose })}
            >
              {tc('delete')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
