'use client';

import { Heart, Wand2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { GarmentLabel, useGarmentName } from '@/components/inspo/garment-label';
import { StyleItems } from '@/components/style/style-items';
import { TryOnResult } from '@/components/try-on-result';
import { Button } from '@/components/ui/button';
import { useAddPieceToWishlist } from '@/lib/hooks/use-inspo';
import {
  type OutfitChanges,
  useDeleteImprovedPicture,
  useImproveOutfit,
  useImprovedPicture,
} from '@/lib/hooks/use-try-on';

function BuyIdea({ type, color }: { type: string; color: string }) {
  const t = useTranslations('outfits.improve');
  const garmentName = useGarmentName();
  const wish = useAddPieceToWishlist();
  const garment = { type, color, pattern: null };

  return (
    <li className="flex flex-wrap items-center gap-2">
      <GarmentLabel garment={garment} />
      <Button
        variant="outline"
        size="sm"
        disabled={wish.isPending || wish.isSuccess}
        aria-label={
          wish.isSuccess ? undefined : t('addToWishlist', { piece: garmentName(garment) })
        }
        onClick={() => wish.mutate({ ...garment, formality: null })}
      >
        <Heart className="h-4 w-4 mr-2" aria-hidden="true" />
        {t(wish.isSuccess ? 'onWishlist' : 'wishlist')}
      </Button>
    </li>
  );
}

function Changes({ changes }: { changes: OutfitChanges }) {
  const t = useTranslations('outfits.improve');
  const tp = useTranslations('outfits.tryOn.poses');

  return (
    <div className="space-y-3 text-sm">
      {changes.owned.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="font-medium">{t('owned')}</h4>
          <StyleItems items={changes.owned} label={t('owned')} />
        </div>
      )}
      {changes.ideas.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="font-medium">{t('ideas')}</h4>
          <ul className="space-y-2">
            {changes.ideas.map((idea) => (
              <BuyIdea key={`${idea.type}-${idea.color}`} {...idea} />
            ))}
          </ul>
        </div>
      )}
      {changes.wear && (
        <p>
          <span className="font-medium">{t('wear')}</span> {t(`wears.${changes.wear}`)}
        </p>
      )}
      {changes.pose !== 'photo' && (
        <p>
          <span className="font-medium">{t('pose')}</span> {tp(changes.pose)}
        </p>
      )}
    </div>
  );
}

/** A picture of the outfit with a random idea. The outfit itself stays as it is. */
export function ImproveOutfit({ outfitId }: { outfitId: string }) {
  const t = useTranslations('outfits.improve');
  const tt = useTranslations('outfits.tryOn');
  const { data: picture } = useImprovedPicture(outfitId);
  const improve = useImproveOutfit(outfitId);
  const remove = useDeleteImprovedPicture(outfitId);
  if (!picture) return null;
  const working = picture.status === 'working';

  return (
    <section className="space-y-3">
      <div>
        <h3 className="font-semibold">{t('title')}</h3>
        <p className="text-sm text-muted-foreground">{t('description')}</p>
      </div>
      <TryOnResult picture={picture} alt={t('pictureAlt')} />
      {picture.image_url && picture.changes && (
        <Changes key={picture.image_url} changes={picture.changes} />
      )}
      <div className="flex flex-wrap gap-2">
        {!working && (
          <Button onClick={() => improve.mutate()} disabled={improve.isPending}>
            <Wand2 className="h-4 w-4 mr-2" />
            {t(picture.image_url ? 'another' : 'improve')}
          </Button>
        )}
        {picture.status !== 'none' && (
          <Button variant="outline" onClick={() => remove.mutate()} disabled={remove.isPending}>
            {tt(working ? 'stop' : 'deletePicture')}
          </Button>
        )}
      </div>
    </section>
  );
}
