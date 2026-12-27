'use client';

import Image from 'next/image';
import { RotateCcw, Trash2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { useGarmentName } from '@/components/inspo/garment-label';
import { StyleItems } from '@/components/style/style-items';
import { TryOnResult } from '@/components/try-on-result';
import { Button } from '@/components/ui/button';
import {
  type ShopPicture,
  useDeleteShopPicture,
  useMakeShopPictureAgain,
  useShopPictures,
} from '@/lib/hooks/use-shop-try-on';

function Picture({ picture }: { picture: ShopPicture }) {
  const t = useTranslations('inspo.shopTryOn');
  const piece = useGarmentName()(picture.piece);
  const again = useMakeShopPictureAgain(picture.id);
  const remove = useDeleteShopPicture(picture.id);
  const working = picture.status === 'working';

  return (
    <li className="space-y-3">
      <div className="flex items-center gap-3">
        <span className="relative h-14 w-14 shrink-0 overflow-hidden rounded-lg border bg-white">
          <Image
            src={picture.shop_url}
            alt={t('shopAlt')}
            fill
            className="object-contain"
            sizes="56px"
          />
        </span>
        <h4 className="font-medium">{piece}</h4>
      </div>
      <TryOnResult picture={picture} alt={t('pictureAlt', { piece })} />
      {picture.items.length > 0 && (
        <div className="space-y-2">
          <p className="text-sm text-muted-foreground">{t('wornWith')}</p>
          <StyleItems items={picture.items} label={t('wornWith')} />
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {!working && (
          <Button
            variant="outline"
            size="sm"
            aria-label={t('againLabel', { piece })}
            disabled={again.isPending}
            onClick={() => again.mutate()}
          >
            <RotateCcw className="h-4 w-4 mr-2" aria-hidden="true" />
            {t('again')}
          </Button>
        )}
        <Button
          variant="ghost"
          size="sm"
          aria-label={t(working ? 'stopLabel' : 'deleteLabel', { piece })}
          disabled={remove.isPending}
          onClick={() => remove.mutate()}
        >
          <Trash2 className="h-4 w-4 mr-2" aria-hidden="true" />
          {t(working ? 'stop' : 'delete')}
        </Button>
      </div>
    </li>
  );
}

/** The user in the pieces of the last week, next to each other to compare. */
export function ShopPictures() {
  const t = useTranslations('inspo.shopTryOn');
  const { data } = useShopPictures(true);
  if (!data || data.pictures.length === 0) return null;

  return (
    <section className="space-y-4">
      <h3 className="font-semibold">{t('title')}</h3>
      <p className="text-sm text-muted-foreground">{t('hint')}</p>
      <ul className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
        {data.pictures.map((picture) => (
          <Picture key={picture.id} picture={picture} />
        ))}
      </ul>
    </section>
  );
}
