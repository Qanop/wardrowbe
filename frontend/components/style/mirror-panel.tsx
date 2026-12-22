'use client';

import { useState } from 'react';
import { Loader2, Sparkles } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Finding } from '@/components/style/finding';
import { PhotoField } from '@/components/style/photo-field';
import { OccasionChips } from '@/components/shared/occasion-chips';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { colorSwatch } from '@/lib/colors';
import { useColorLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { useOutfitMirror, type MirrorResult } from '@/lib/hooks/use-style';

function Result({ result }: { result: MirrorResult }) {
  const t = useTranslations('style.mirror');
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const names = result.garments.map((garment) =>
    garment.color
      ? t('garment', { type: typeLabel(garment.type), color: colorLabel(garment.color) })
      : typeLabel(garment.type)
  );
  const works = result.findings.filter((finding) => finding.tone === 'works');
  const improve = result.findings.filter((finding) => finding.tone === 'improve');

  return (
    <div className="space-y-6" role="status">
      <div className="space-y-2">
        <h3 className="font-semibold">{t('seen')}</h3>
        <ul className="flex flex-wrap gap-2">
          {result.garments.map((garment, index) => (
            <li key={index}>
              <Badge variant="outline" className="gap-1.5 font-normal">
                {garment.color && (
                  <span
                    className="h-3 w-3 rounded-full border"
                    style={{ backgroundColor: colorSwatch(garment.color) }}
                    aria-hidden="true"
                  />
                )}
                {names[index]}
              </Badge>
            </li>
          ))}
        </ul>
      </div>
      {result.comment && (
        <blockquote className="border-l-2 pl-4 text-sm italic text-muted-foreground">
          {result.comment}
        </blockquote>
      )}
      {works.length > 0 && (
        <section className="space-y-2">
          <h3 className="font-semibold">{t('works')}</h3>
          <ul className="space-y-2">
            {works.map((finding) => (
              <Finding key={finding.code} finding={finding} garments={names} />
            ))}
          </ul>
        </section>
      )}
      <section className="space-y-2">
        <h3 className="font-semibold">{t('improve')}</h3>
        {improve.length > 0 ? (
          <ul className="space-y-2">
            {improve.map((finding) => (
              <Finding key={finding.code} finding={finding} garments={names} />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">{t('nothingToChange')}</p>
        )}
      </section>
    </div>
  );
}

export function MirrorPanel() {
  const t = useTranslations('style.mirror');
  const [photo, setPhoto] = useState<File | null>(null);
  const [occasion, setOccasion] = useState<string | null>(null);
  const mirror = useOutfitMirror();

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-8 md:grid-cols-[minmax(0,20rem)_1fr]">
        <div className="space-y-4">
          <PhotoField
            file={photo}
            label={t('choosePhoto')}
            disabled={mirror.isPending}
            onChange={(file) => {
              setPhoto(file);
              mirror.reset();
            }}
          />
          <div className="space-y-2">
            <p className="text-sm font-medium">{t('occasion')}</p>
            <OccasionChips
              selected={occasion}
              onSelect={(value) => setOccasion((current) => (current === value ? null : value))}
            />
          </div>
          <Button
            className="w-full"
            disabled={!photo || mirror.isPending}
            onClick={() => photo && mirror.mutate({ image: photo, occasion })}
          >
            {mirror.isPending ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : (
              <Sparkles className="mr-2 h-4 w-4" />
            )}
            {mirror.isPending ? t('looking') : t('ask')}
          </Button>
        </div>
        {mirror.data ? (
          <Result result={mirror.data} />
        ) : (
          <p className="self-center text-sm text-muted-foreground">
            {mirror.isPending ? t('patience') : t('empty')}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
