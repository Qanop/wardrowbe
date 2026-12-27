'use client';

import { useRef, useState } from 'react';
import { Camera, Heart, Loader2, User } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { useGarmentName } from '@/components/inspo/garment-label';
import { ShopPictures } from '@/components/inspo/shop-pictures';
import { TagSelect } from '@/components/item-tags-editor';
import { StyleItems } from '@/components/style/style-items';
import { AddTryOnPhoto } from '@/components/try-on-card';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { FORMALITY_VALUES, PATTERN_VALUES } from '@/lib/generated/garment-vocabulary';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import {
  useAddPieceToWishlist,
  useBuyCheck,
  useReadPiecePhoto,
  type BuyCheck,
  type Piece,
} from '@/lib/hooks/use-inspo';
import { useTryOnShopPiece } from '@/lib/hooks/use-shop-try-on';
import type { MirrorGarment, StyleItem } from '@/lib/hooks/use-style';
import {
  useClothingColors,
  useClothingTypes,
  useFormalityLabel,
  usePatternLabel,
} from '@/lib/hooks/use-translated-constants';
import { useTryOnPhoto } from '@/lib/hooks/use-try-on';
import { ACCEPTED_IMAGE_INPUT } from '@/lib/image-types';

type Draft = { [K in keyof Piece]: string | null };

const EMPTY: Draft = { type: null, color: null, pattern: null, formality: null };

/** `onTryOn` shows the user in the piece together with one of the outfits. */
function Result({ result, onTryOn }: {
  result: BuyCheck;
  onTryOn?: (outfit: StyleItem[]) => void;
}) {
  const t = useTranslations('inspo.buyCheck');
  const ts = useTranslations('inspo.shopTryOn');
  const total = result.outfit_total;

  return (
    <div className="space-y-6" role="status">
      <section className="space-y-3">
        <h3 className="font-semibold">
          {t(result.matches.length > 0 ? 'similar' : 'nothingSimilar')}
        </h3>
        {result.matches.length > 0 && <StyleItems items={result.matches} label={t('similar')} />}
      </section>
      {total === null ? (
        <p className="text-sm text-muted-foreground">{t('notCounted')}</p>
      ) : total === 0 ? (
        <p className="text-sm">{t('noOutfits')}</p>
      ) : (
        <section className="space-y-3">
          <h3 className="font-semibold">{t('outfits', { count: total })}</h3>
          <ul className="flex flex-wrap gap-x-8 gap-y-4">
            {result.outfits.map((outfit, index) => (
              <li key={index} className="space-y-2">
                <StyleItems items={outfit} label={t('outfit', { number: index + 1 })} />
                {onTryOn && (
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={ts('outfitLabel', { number: index + 1 })}
                    onClick={() => onTryOn(outfit)}
                  >
                    <User className="mr-2 h-4 w-4" aria-hidden="true" />
                    {ts('action')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {result.palette && <p className="text-sm">{t(`palette.${result.palette}`)}</p>}
    </div>
  );
}

export function BuyCheckPanel() {
  const t = useTranslations('inspo.buyCheck');
  const ts = useTranslations('inspo.shopTryOn');
  const aiUiEnabled = useAiUiEnabled();
  const garmentName = useGarmentName();
  const types = useClothingTypes();
  const colors = useClothingColors();
  const patternLabel = usePatternLabel();
  const formalityLabel = useFormalityLabel();
  const input = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [seen, setSeen] = useState<MirrorGarment[]>([]);
  const photo = useReadPiecePhoto();
  const check = useBuyCheck();
  const wish = useAddPieceToWishlist();
  const [shopPhoto, setShopPhoto] = useState<File | null>(null);
  const { data: me } = useTryOnPhoto();
  const tryOn = useTryOnShopPiece();

  // An answer is only about the piece it was asked for.
  const change = (next: Draft) => {
    setDraft(next);
    check.reset();
    wish.reset();
  };
  const fill = ({ type, color, pattern, formality }: MirrorGarment) =>
    change({ type, color, pattern, formality });
  const pick = (file: File) => {
    setShopPhoto(file);
    if (aiUiEnabled) read(file);
  };
  const read = (file: File) =>
    photo.mutate(file, {
      onSuccess: ({ garments }) => {
        setSeen(garments);
        fill(garments[0]);
      },
    });

  const piece = draft.type && draft.color ? (draft as Piece) : null;
  const seeOnMe =
    piece && shopPhoto && me?.enabled && me.image_url && !tryOn.isPending
      ? (outfit: StyleItem[]) =>
          tryOn.mutate({ photo: shopPhoto, piece, itemIds: outfit.map((item) => item.id) })
      : undefined;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-8 md:grid-cols-[minmax(0,18rem)_1fr]">
        <div className="space-y-4">
          {(aiUiEnabled || me?.enabled) && (
            <div className="space-y-2">
              <Button
                variant="outline"
                disabled={photo.isPending}
                onClick={() => input.current?.click()}
              >
                {photo.isPending ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Camera className="mr-2 h-4 w-4" aria-hidden="true" />
                )}
                {photo.isPending ? t('reading') : aiUiEnabled ? t('photo') : ts('addPhoto')}
              </Button>
              <input
                ref={input}
                type="file"
                accept={ACCEPTED_IMAGE_INPUT}
                aria-label={aiUiEnabled ? t('photo') : ts('addPhoto')}
                className="hidden"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) pick(file);
                  // Lets the same file be picked again.
                  event.target.value = '';
                }}
              />
              {shopPhoto && <p className="text-sm break-all">{shopPhoto.name}</p>}
              <p className="text-xs text-muted-foreground">
                {me?.enabled ? ts('photoPrivacy') : t('photoPrivacy')}
              </p>
            </div>
          )}
          {seen.length > 1 && (
            <div className="space-y-2">
              <p className="text-sm font-medium">{t('which')}</p>
              <div className="flex flex-wrap gap-2">
                {seen.map((garment, index) => (
                  <Button key={index} variant="secondary" size="sm" onClick={() => fill(garment)}>
                    {garmentName(garment)}
                  </Button>
                ))}
              </div>
            </div>
          )}
          <TagSelect
            label={t('type')}
            noneLabel={t('choose')}
            value={draft.type}
            options={types}
            onChange={(type) => change({ ...draft, type })}
          />
          <TagSelect
            label={t('color')}
            noneLabel={t('choose')}
            value={draft.color}
            options={colors.map(({ value, name, hex }) => ({ value, label: name, hex }))}
            onChange={(color) => change({ ...draft, color })}
          />
          <TagSelect
            label={t('pattern')}
            noneLabel={t('notSure')}
            value={draft.pattern}
            options={PATTERN_VALUES.map((value) => ({ value, label: patternLabel(value) }))}
            onChange={(pattern) => change({ ...draft, pattern })}
          />
          <TagSelect
            label={t('formality')}
            noneLabel={t('notSure')}
            value={draft.formality}
            options={FORMALITY_VALUES.map((value) => ({ value, label: formalityLabel(value) }))}
            onChange={(formality) => change({ ...draft, formality })}
          />
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={!piece || check.isPending}
              onClick={() => piece && check.mutate(piece)}
            >
              {check.isPending && (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
              )}
              {t('check')}
            </Button>
            <Button
              variant="outline"
              disabled={!piece || wish.isPending || wish.isSuccess}
              onClick={() => piece && wish.mutate(piece)}
            >
              <Heart
                className={wish.isSuccess ? 'mr-2 h-4 w-4 fill-current' : 'mr-2 h-4 w-4'}
                aria-hidden="true"
              />
              {t(wish.isSuccess ? 'wished' : 'wish')}
            </Button>
            {me?.enabled && me.image_url && (
              <Button variant="outline" disabled={!seeOnMe} onClick={() => seeOnMe?.([])}>
                {tryOn.isPending ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <User className="mr-2 h-4 w-4" aria-hidden="true" />
                )}
                {ts('action')}
              </Button>
            )}
          </div>
          {me?.enabled && me.image_url && piece && !shopPhoto && (
            <p className="text-xs text-muted-foreground">{ts('needsShopPhoto')}</p>
          )}
          {me?.enabled && !me.image_url && (
            <div className="space-y-2 border-t pt-4">
              <p className="text-sm font-medium">{ts('action')}</p>
              <AddTryOnPhoto />
            </div>
          )}
        </div>
        {check.data && <Result result={check.data} onTryOn={seeOnMe} />}
      </CardContent>
      {me?.enabled && (
        <CardContent className="empty:hidden">
          <ShopPictures />
        </CardContent>
      )}
    </Card>
  );
}
