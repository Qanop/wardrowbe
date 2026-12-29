'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { Luggage, MapPin, RefreshCw, Sparkles } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { DayCard } from '@/components/plan/day-card';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { ApiError } from '@/lib/api';
import { PREFERENCE_DEFAULTS } from '@/lib/generated/preference-defaults';
import { useOutfits, usePlanDay, useSkipOutfits } from '@/lib/hooks/use-outfits';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useUserToday } from '@/lib/hooks/use-user';
import { useForecast } from '@/lib/hooks/use-weather';
import { outfitsByDay } from '@/lib/outfits/plan';
import { MAX_PAGE_SIZE } from '@/lib/pagination';
import { addDays } from '@/lib/utils';

const DAYS = 7;

export default function PlanPage() {
  const t = useTranslations('plan');
  const tSheet = useTranslations('sheet');
  const today = useUserToday()();
  const { data: preferences, isLoading: preferencesLoading } = usePreferences();
  const forecast = useForecast(DAYS);
  const outfits = useOutfits(
    { date_from: today, date_to: addDays(today, DAYS - 1), is_pairing: false },
    1,
    MAX_PAGE_SIZE,
  );
  const planDay = usePlanDay();
  const skipOutfits = useSkipOutfits();
  const [occasions, setOccasions] = useState<Record<string, string>>({});
  const [planning, setPlanning] = useState<string | null>(null);
  const [planningAll, setPlanningAll] = useState(false);
  const stopped = useRef(false);

  useEffect(() => {
    stopped.current = false;
    return () => {
      stopped.current = true;
    };
  }, []);

  const days = (forecast.data ?? []).filter((day) => day.date >= today);
  const planned = outfitsByDay(outfits.data?.outfits ?? []);
  const outfitFor = (date: string) => planned.get(date)?.[0];
  const emptyDays = days.filter((day) => !planned.has(day.date));
  // Today's stays, it may be worn already.
  const changeableDays = days.filter(({ date }) => {
    const outfit = outfitFor(date);
    return date > today && outfit?.status === 'pending' && outfit.source !== 'manual';
  });
  const busy = planning !== null || planningAll || skipOutfits.isPending;
  const occasionFor = (date: string) =>
    occasions[date] ??
    outfitFor(date)?.occasion ??
    preferences?.default_occasion ??
    PREFERENCE_DEFAULTS.default_occasion;

  // All of the day's outfits, or an older suggestion would take the place of the removed one.
  const removable = (date: string) =>
    (planned.get(date) ?? []).filter(({ source }) => source !== 'manual').map(({ id }) => id);

  // The shared error handler has already told the user why a day failed.
  const plan = async (date: string): Promise<boolean> => {
    setPlanning(date);
    try {
      await planDay.mutateAsync({
        date,
        occasion: occasionFor(date),
        replaces: outfitFor(date)?.id,
      });
      return true;
    } catch {
      return false;
    } finally {
      setPlanning(null);
    }
  };

  // One at a time, because each day avoids the clothes of the days planned before it.
  const planDays = async (chosen: typeof days) => {
    stopped.current = false;
    setPlanningAll(true);
    for (const day of chosen) {
      if (stopped.current || !(await plan(day.date))) break;
    }
    setPlanningAll(false);
  };

  let body;
  if (forecast.isError) {
    const needsLocation =
      forecast.error instanceof ApiError && forecast.error.code === 'LOCATION_NOT_SET';
    body = (
      <Alert>
        <MapPin className="h-4 w-4" aria-hidden="true" />
        <AlertDescription className="space-y-3">
          <p>{t(needsLocation ? 'needsLocation' : 'forecastFailed')}</p>
          {needsLocation && (
            <Button asChild variant="outline" size="sm">
              <Link href="/dashboard/settings">{t('setLocation')}</Link>
            </Button>
          )}
        </AlertDescription>
      </Alert>
    );
  } else if (forecast.isPending || outfits.isPending || preferencesLoading) {
    body = <Skeleton className="h-96 w-full" />;
  } else if (!outfits.isError) {
    body = days.map((day) => (
      <DayCard
        key={day.date}
        day={day}
        outfit={outfitFor(day.date)}
        occasion={occasionFor(day.date)}
        unit={preferences?.temperature_unit ?? PREFERENCE_DEFAULTS.temperature_unit}
        planning={planning === day.date}
        disabled={busy}
        onOccasionChange={(occasion) => setOccasions({ ...occasions, [day.date]: occasion })}
        onPlan={() => plan(day.date)}
        onRemove={() => skipOutfits.mutate(removable(day.date))}
      />
    ));
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
          <p className="text-muted-foreground">{t('description')}</p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button asChild variant="outline">
            <Link href="/dashboard/outfits/sheet">
              <Luggage className="mr-2 h-4 w-4" aria-hidden="true" />
              {tSheet('link')}
            </Link>
          </Button>
          {planningAll ? (
            <Button variant="outline" onClick={() => (stopped.current = true)}>
              {t('stop')}
            </Button>
          ) : (
            outfits.isSuccess && (
              <>
                {changeableDays.length > 1 && (
                  <Button variant="outline" onClick={() => planDays(changeableDays)} disabled={busy}>
                    <RefreshCw className="mr-2 h-4 w-4" aria-hidden="true" />
                    {t('planAgain')}
                  </Button>
                )}
                {emptyDays.length > 0 && (
                  <Button onClick={() => planDays(emptyDays)} disabled={busy}>
                    <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
                    {t('planAll')}
                  </Button>
                )}
              </>
            )
          )}
        </div>
      </div>
      {body}
    </div>
  );
}
