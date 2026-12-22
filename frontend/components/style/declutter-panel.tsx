'use client';

import { useState } from 'react';
import Image from 'next/image';
import { Check, Clock, Copy, HandHeart, Shirt, Tag, Undo2 } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  type DeclutterItem,
  type StoredDecision,
  useDeclutterDecision,
  useDeclutterList,
} from '@/lib/hooks/use-declutter';
import { useFormatPrice } from '@/lib/hooks/use-format-price';
import { useColorLabel, useMaterialLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { formatDate } from '@/lib/utils';

interface Decided {
  item: DeclutterItem;
  decision: StoredDecision | 'later';
}

const DAYS_PER_MONTH = 365 / 12;
const LONG_DATE = { day: 'numeric', month: 'long', year: 'numeric' } as const;

/** What is stored about the item and nothing else, so the listing promises nothing untrue. */
function useListingText() {
  const t = useTranslations('style.declutter.listing');
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const materialLabel = useMaterialLabel();

  return ({ type, brand, primary_color, material, size }: DeclutterItem) => {
    const typeName = type === 'unknown' ? '' : typeLabel(type);
    return [
      brand && typeName ? t('branded', { brand, type: typeName }) : brand || typeName,
      primary_color && t('color', { value: colorLabel(primary_color) }),
      material && t('material', { value: materialLabel(material) }),
      size && t('size', { value: size }),
    ]
      .filter(Boolean)
      .join('\n');
  };
}

function Listing({ text }: { text: string }) {
  const t = useTranslations('style.declutter.listing');
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch {
      // Browsers block the clipboard on plain http, which self-hosted installs may use.
      toast.error(t('copyFailed'));
    }
  };

  return (
    <div className="space-y-2">
      <h4 className="text-sm font-medium">{t('title')}</h4>
      <p className="whitespace-pre-line rounded-md bg-muted p-3 text-sm">{text}</p>
      <Button variant="outline" size="sm" onClick={copy}>
        {copied ? (
          <Check className="mr-2 h-4 w-4" aria-hidden="true" />
        ) : (
          <Copy className="mr-2 h-4 w-4" aria-hidden="true" />
        )}
        {copied ? t('copied') : t('copy')}
      </Button>
    </div>
  );
}

function Piece({ item, name }: { item: DeclutterItem; name: string }) {
  const t = useTranslations('style.declutter');
  const locale = useLocale();
  const formatPrice = useFormatPrice();
  const photo = item.medium_url ?? item.thumbnail_url;

  const facts: [string, string | number][] = [
    [t('facts.wears'), item.wear_count],
    [
      t('facts.lastWorn'),
      item.last_worn_at ? formatDate(item.last_worn_at, locale, LONG_DATE) : t('facts.noDate'),
    ],
  ];
  if (item.wear_count > 0 && item.cost_per_wear !== null) {
    facts.push([t('facts.costPerWear'), formatPrice(item.cost_per_wear)]);
  } else if (item.purchase_price !== null) {
    facts.push([t('facts.price'), formatPrice(item.purchase_price)]);
  }

  return (
    <div className="flex flex-col gap-4 sm:flex-row">
      <div className="relative flex aspect-square w-full max-w-60 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-muted">
        {photo ? (
          <Image src={photo} alt="" fill className="object-contain" sizes="240px" />
        ) : (
          <Shirt className="h-10 w-10 text-muted-foreground" aria-hidden="true" />
        )}
      </div>
      <div className="min-w-0 space-y-3">
        <div className="space-y-1">
          <h3 className="break-words font-semibold">{name}</h3>
          <p className="text-sm">
            {t(`reasons.${item.reason}`, {
              date: formatDate(item.added_on, locale, LONG_DATE),
              count: item.group_total,
            })}
          </p>
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          {facts.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-muted-foreground">{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}

export function DeclutterPanel() {
  const t = useTranslations('style.declutter');
  const typeLabel = useTypeLabel();
  const listingText = useListingText();
  const { data, isError } = useDeclutterList();
  const store = useDeclutterDecision();
  const [decided, setDecided] = useState<Decided[]>([]);

  const queue = (data?.items ?? []).filter((item) => !decided.some((d) => d.item.id === item.id));
  const current = queue[0];
  const last = decided[decided.length - 1];
  const nameOf = (item: DeclutterItem) => item.name || typeLabel(item.type);

  // The wardrobe check above already says why there is nothing to go through.
  if (!isError && !current && !last) return null;

  // A failed request is reported by the query client; the piece then stays where it was.
  const decide = (decision: Decided['decision']) => {
    const add = () => setDecided((before) => [...before, { item: current, decision }]);
    if (decision === 'later') add();
    else store.mutate({ id: current.id, decision }, { onSuccess: add });
  };
  const undo = () => {
    const remove = () => setDecided((before) => before.slice(0, -1));
    if (last.decision === 'later') remove();
    else store.mutate({ id: last.item.id, decision: last.decision, undo: true }, { onSuccess: remove });
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        {current && data ? (
          <div className="space-y-4">
            <p className="text-sm text-muted-foreground">{t('left', { count: queue.length })}</p>
            <Piece item={current} name={nameOf(current)} />
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => decide('keep')} disabled={store.isPending}>
                <Check className="mr-2 h-4 w-4" aria-hidden="true" />
                {t('keep')}
              </Button>
              <Button variant="outline" onClick={() => decide('sell')} disabled={store.isPending}>
                <Tag className="mr-2 h-4 w-4" aria-hidden="true" />
                {t('sell')}
              </Button>
              <Button variant="outline" onClick={() => decide('donate')} disabled={store.isPending}>
                <HandHeart className="mr-2 h-4 w-4" aria-hidden="true" />
                {t('donate')}
              </Button>
              <Button variant="ghost" onClick={() => decide('later')} disabled={store.isPending}>
                <Clock className="mr-2 h-4 w-4" aria-hidden="true" />
                {t('later')}
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              {t('keepHint', { count: Math.round(data.keep_days / DAYS_PER_MONTH) })}
            </p>
          </div>
        ) : isError ? (
          <p className="text-sm text-muted-foreground">{t('loadError')}</p>
        ) : (
          <div className="space-y-3">
            <p className="text-sm">{t('done')}</p>
            {decided.some((d) => d.decision === 'later') && (
              <Button
                variant="outline"
                onClick={() => setDecided((before) => before.filter((d) => d.decision !== 'later'))}
              >
                {t('again')}
              </Button>
            )}
          </div>
        )}
        {last && (
          <div className="space-y-3 rounded-lg border p-4">
            <div className="flex items-center justify-between gap-4">
              <p role="status" className="min-w-0 break-words text-sm">
                {t(`decided.${last.decision}`, { name: nameOf(last.item) })}
              </p>
              <Button variant="ghost" size="sm" onClick={undo} disabled={store.isPending}>
                <Undo2 className="mr-2 h-4 w-4" aria-hidden="true" />
                {t('undo')}
              </Button>
            </div>
            {last.decision === 'sell' && (
              <Listing key={last.item.id} text={listingText(last.item)} />
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
