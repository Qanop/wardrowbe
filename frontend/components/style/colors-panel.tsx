'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { StyleItems } from '@/components/style/style-items';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { colorSwatch } from '@/lib/colors';
import { useColorLabel } from '@/lib/hooks/use-translated-constants';
import {
  COLOR_TRAITS,
  useApplyStyleColors,
  useSaveStyleColors,
  useStyleColors,
  type ColorProfile,
  type ColorTrait,
  type ColorTraits,
  type StyleColors,
} from '@/lib/hooks/use-style';
import { cn } from '@/lib/utils';

const TRAITS = Object.keys(COLOR_TRAITS) as ColorTrait[];

function isComplete(traits: Partial<ColorTraits>): traits is ColorTraits {
  return TRAITS.every((trait) => traits[trait]);
}

function TraitQuestion({
  trait,
  value,
  onChange,
}: {
  trait: ColorTrait;
  value: string | undefined;
  onChange: (value: string) => void;
}) {
  const t = useTranslations('style.colors.quiz');
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{t(`${trait}.question`)}</legend>
      <div className="grid gap-2 sm:grid-cols-3">
        {COLOR_TRAITS[trait].map((option) => (
          <label
            key={option}
            className={cn(
              'cursor-pointer rounded-lg border-2 p-3 transition-colors focus-within:ring-2 focus-within:ring-ring hover:bg-muted/50',
              value === option ? 'border-primary bg-muted/50' : 'border-muted'
            )}
          >
            <input
              type="radio"
              name={trait}
              value={option}
              checked={value === option}
              onChange={() => onChange(option)}
              className="sr-only"
            />
            <span className="block text-sm font-medium">{t(`${trait}.${option}.label`)}</span>
            <span className="block text-xs text-muted-foreground">
              {t(`${trait}.${option}.hint`)}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Quiz({ initial, onDone }: { initial?: ColorTraits; onDone?: () => void }) {
  const t = useTranslations('style.colors');
  const tc = useTranslations('common');
  const [traits, setTraits] = useState<Partial<ColorTraits>>(initial ?? {});
  const save = useSaveStyleColors();

  return (
    <form
      className="space-y-6"
      onSubmit={(event) => {
        event.preventDefault();
        if (isComplete(traits)) save.mutate(traits, { onSuccess: onDone });
      }}
    >
      {TRAITS.map((trait) => (
        <TraitQuestion
          key={trait}
          trait={trait}
          value={traits[trait]}
          onChange={(value) => setTraits((current) => ({ ...current, [trait]: value }))}
        />
      ))}
      <div className="flex gap-2">
        <Button type="submit" disabled={!isComplete(traits) || save.isPending}>
          {t('showSeason')}
        </Button>
        {onDone && (
          <Button type="button" variant="ghost" onClick={onDone}>
            {tc('cancel')}
          </Button>
        )}
      </div>
    </form>
  );
}

function ColorNames({ title, colors }: { title: string; colors: string[] }) {
  const colorLabel = useColorLabel();
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-medium">{title}</h4>
      <ul className="flex flex-wrap gap-x-4 gap-y-2">
        {colors.map((color) => (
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
  );
}

function Season({
  profile,
  data,
  onEdit,
}: {
  profile: ColorProfile;
  data: StyleColors;
  onEdit: () => void;
}) {
  const t = useTranslations('style.colors');
  const apply = useApplyStyleColors();
  const save = useSaveStyleColors();

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <h3 className="text-xl font-semibold">{t(`seasons.${profile.season}.name`)}</h3>
        <p className="text-sm text-muted-foreground">{t(`seasons.${profile.season}.description`)}</p>
        <div className="flex h-16 overflow-hidden rounded-lg border" aria-hidden="true">
          {profile.palette.map((hex) => (
            <span key={hex} className="flex-1" style={{ backgroundColor: hex }} />
          ))}
        </div>
        <p className="text-xs text-muted-foreground">
          {t('runnerUp', { season: t(`seasons.${profile.runner_up}.name`) })}
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <ColorNames title={t('best')} colors={profile.best} />
        <ColorNames title={t('avoid')} colors={profile.avoid} />
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={apply.isPending}
          onClick={() => apply.mutate(undefined, { onSuccess: () => toast.success(t('applied')) })}
        >
          {t('apply')}
        </Button>
        <Button variant="outline" onClick={onEdit}>
          {t('edit')}
        </Button>
        <Button variant="ghost" disabled={save.isPending} onClick={() => save.mutate(null)}>
          {t('remove')}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">{t('applyHint')}</p>
      {data.best_items.total > 0 && (
        <section className="space-y-2">
          <h4 className="font-medium">{t('bestItems', { count: data.best_items.total })}</h4>
          <StyleItems
            items={data.best_items.items}
            label={t('bestItems', { count: data.best_items.total })}
          />
        </section>
      )}
      {data.avoid_items.total > 0 && (
        <section className="space-y-2">
          <h4 className="font-medium">{t('avoidItems', { count: data.avoid_items.total })}</h4>
          <p className="text-xs text-muted-foreground">{t('avoidItemsHint')}</p>
          <StyleItems
            items={data.avoid_items.items}
            label={t('avoidItems', { count: data.avoid_items.total })}
          />
        </section>
      )}
    </div>
  );
}

export function ColorsPanel() {
  const t = useTranslations('style.colors');
  const { data, isPending, isError } = useStyleColors();
  const [editing, setEditing] = useState(false);

  let body;
  if (isError) {
    body = <p className="text-sm text-muted-foreground">{t('loadError')}</p>;
  } else if (isPending) {
    body = <Skeleton className="h-64 w-full" />;
  } else if (data.profile && !editing) {
    body = <Season profile={data.profile} data={data} onEdit={() => setEditing(true)} />;
  } else {
    body = (
      <Quiz
        initial={data.profile?.traits}
        onDone={data.profile ? () => setEditing(false) : undefined}
      />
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
