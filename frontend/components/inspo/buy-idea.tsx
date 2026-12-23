'use client';

import { Heart } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { GarmentLabel, useGarmentName } from '@/components/inspo/garment-label';
import { Button } from '@/components/ui/button';
import { useAddPieceToWishlist } from '@/lib/hooks/use-inspo';

interface BuyIdeaProps {
  type: string;
  color: string;
  pattern?: string | null;
  subtype?: string | null;
}

/** A piece the user does not own, with a button that puts it on the wishlist. */
export function BuyIdea({ type, color, pattern = null, subtype = null }: BuyIdeaProps) {
  const t = useTranslations('outfits.improve');
  const garmentName = useGarmentName();
  const wish = useAddPieceToWishlist();
  const garment = { type, color, pattern, subtype };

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
        onClick={() => wish.mutate({ type, color, pattern, formality: null })}
      >
        <Heart className="h-4 w-4 mr-2" aria-hidden="true" />
        {t(wish.isSuccess ? 'onWishlist' : 'wishlist')}
      </Button>
    </li>
  );
}
