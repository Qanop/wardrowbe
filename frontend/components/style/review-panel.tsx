'use client';

import { useFormatter, useTranslations } from 'next-intl';
import { StyleItems } from '@/components/style/style-items';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { colorSwatch } from '@/lib/colors';
import {
  useColorLabel,
  useOccasionLabel,
  useSeasonLabel,
} from '@/lib/hooks/use-translated-constants';
import { useWardrobeReview, type WardrobeGap } from '@/lib/hooks/use-style';

const SEVERITY_VARIANT = { high: 'destructive', medium: 'default', low: 'secondary' } as const;

function Gap({ gap }: { gap: WardrobeGap }) {
  const t = useTranslations('style.review');
  const format = useFormatter();
  const occasionLabel = useOccasionLabel();
  const seasonLabel = useSeasonLabel();

  return (
    <li className="flex items-start justify-between gap-4 rounded-lg border p-3">
      <p className="text-sm">
        {t(`gaps.${gap.code}`, {
          regions: format.list(gap.regions.map((region) => t(`regions.${region}`))),
          occasion: gap.occasion ? occasionLabel(gap.occasion) : '',
          season: gap.season ? seasonLabel(gap.season) : '',
        })}
      </p>
      <Badge variant={SEVERITY_VARIANT[gap.severity]} className="shrink-0">
        {t(`severity.${gap.severity}`)}
      </Badge>
    </li>
  );
}

export function ReviewPanel() {
  const t = useTranslations('style.review');
  const colorLabel = useColorLabel();
  const { data, isPending, isError } = useWardrobeReview();

  let body;
  if (isError) {
    body = <p className="text-sm text-muted-foreground">{t('loadError')}</p>;
  } else if (isPending) {
    body = <Skeleton className="h-64 w-full" />;
  } else if (!data.enough_items) {
    body = <p className="text-sm text-muted-foreground">{t('tooFew')}</p>;
  } else {
    body = (
      <div className="space-y-8">
        <section className="space-y-3">
          <h3 className="font-semibold">{t('add')}</h3>
          {data.gaps.length > 0 ? (
            <ul className="space-y-2">
              {data.gaps.map((gap) => (
                <Gap key={[gap.code, gap.occasion, gap.season, ...gap.regions].join('-')} gap={gap} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">{t('noGaps')}</p>
          )}
          {data.missing_colors.length > 0 && (
            <div className="space-y-2 pt-2">
              <p className="text-sm">{t('missingColors')}</p>
              <ul className="flex flex-wrap gap-x-4 gap-y-2">
                {data.missing_colors.map((color) => (
                  <li key={color} className="flex items-center gap-1.5 text-sm">
                    <span
                      className="h-4 w-4 rounded-full border"
                      style={{ backgroundColor: colorSwatch(color) }}
                      aria-hidden="true"
                    />
                    {colorLabel(color)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
        <section className="space-y-4">
          <h3 className="font-semibold">{t('retire')}</h3>
          {data.retire.length > 0 ? (
            data.retire.map((group) => (
              <div key={`${group.code}-${group.items[0]?.id}`} className="space-y-2">
                <p className="text-sm">{t(`retireGroups.${group.code}`, { count: group.total })}</p>
                <StyleItems
                  items={group.items}
                  label={t(`retireGroups.${group.code}`, { count: group.total })}
                />
              </div>
            ))
          ) : (
            data.enough_wear_logged && (
              <p className="text-sm text-muted-foreground">{t('nothingToRetire')}</p>
            )
          )}
          {!data.enough_wear_logged && (
            <p className="text-sm text-muted-foreground">{t('fewWears')}</p>
          )}
        </section>
      </div>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent>{body}</CardContent>
    </Card>
  );
}
