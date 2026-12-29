'use client';

import { Droplets, Loader2, RefreshCw, Sparkles, X } from 'lucide-react';
import { useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { ChangePiece } from '@/components/plan/change-piece';
import { SeeOnMe, useHasPictureOnMe } from '@/components/see-on-me';
import { StyleItems } from '@/components/style/style-items';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useOccasionOptions, useWeatherConditionLabel } from '@/lib/hooks/use-translated-constants';
import { isOutfitWorn } from '@/lib/outfits/outfit-response';
import { type TempUnit, formatTemp } from '@/lib/temperature';
import type { ForecastDay, Outfit, OutfitItem } from '@/lib/types';
import { cn, formatDate } from '@/lib/utils';

interface DayCardProps {
  day: ForecastDay;
  outfit: Outfit | undefined;
  occasion: string;
  unit: TempUnit;
  planning: boolean;
  disabled: boolean;
  onOccasionChange: (occasion: string) => void;
  onPlan: () => void;
  onRemove: () => void;
}

interface PlannedItemsProps {
  outfit: Outfit;
  name: string;
  canChange: boolean;
  disabled: boolean;
}

function PlannedItems({ outfit, name, canChange, disabled }: PlannedItemsProps) {
  const t = useTranslations('plan');
  const [piece, setPiece] = useState<OutfitItem | null>(null);
  const pictured = useHasPictureOnMe(outfit.id);

  return (
    <>
      {canChange && <p className="text-xs text-muted-foreground">{t('piece.hint')}</p>}
      <div className={cn('flex gap-3 sm:gap-4', !pictured && 'flex-col')}>
        <StyleItems
          items={outfit.items}
          label={t('outfit', { day: name })}
          column={pictured}
          onPick={canChange ? (item) => !disabled && setPiece(item) : undefined}
        />
        <SeeOnMe outfitId={outfit.id} name={name} />
      </div>
      {piece && <ChangePiece outfit={outfit} piece={piece} onClose={() => setPiece(null)} />}
    </>
  );
}

export function DayCard({
  day,
  outfit,
  occasion,
  unit,
  planning,
  disabled,
  onOccasionChange,
  onPlan,
  onRemove,
}: DayCardProps) {
  const t = useTranslations('plan');
  const locale = useLocale();
  const outfitTitle = useOutfitTitle();
  const conditionLabel = useWeatherConditionLabel();
  const occasions = useOccasionOptions([occasion]);
  const name = formatDate(day.date, locale, { weekday: 'long', day: 'numeric', month: 'long' });
  const worn = !!outfit && isOutfitWorn(outfit);
  const canChange = !worn && outfit?.source !== 'manual';

  return (
    <Card>
      <CardContent className="space-y-4 p-4 sm:p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="font-semibold">{name}</h2>
          <p className="flex flex-wrap items-center gap-x-3 text-sm text-muted-foreground">
            <span>{conditionLabel(day.condition)}</span>
            <span>
              {formatTemp(day.temp_min, unit)} / {formatTemp(day.temp_max, unit)}
            </span>
            <span className="flex items-center gap-1">
              <Droplets className="h-3.5 w-3.5" aria-hidden="true" />
              <span aria-hidden="true">{day.precipitation_chance}%</span>
              <span className="sr-only">{t('rain', { percent: day.precipitation_chance })}</span>
            </span>
          </p>
        </div>

        {outfit ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-sm">{outfitTitle(outfit)}</p>
              {worn && <Badge variant="secondary">{t('worn')}</Badge>}
            </div>
            <PlannedItems
              outfit={outfit}
              name={name}
              canChange={canChange}
              disabled={disabled}
            />
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">{t('empty')}</p>
        )}

        {canChange && (
          <div className="flex flex-wrap items-center gap-2">
            <Select value={occasion} onValueChange={onOccasionChange} disabled={disabled}>
              <SelectTrigger className="w-40" aria-label={t('occasion', { day: name })}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {occasions.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button variant={outfit ? 'outline' : 'default'} onClick={onPlan} disabled={disabled}>
              {planning ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
              ) : outfit ? (
                <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" />
              ) : (
                <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
              )}
              {planning ? t('planning') : outfit ? t('another') : t('plan')}
            </Button>
            {outfit && (
              <Button variant="ghost" onClick={onRemove} disabled={disabled}>
                <X className="mr-2 h-4 w-4" aria-hidden="true" />
                {t('remove')}
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
