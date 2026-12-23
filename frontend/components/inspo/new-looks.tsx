'use client';

import { RotateCcw, Shirt, ThumbsUp } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { BuyIdea } from '@/components/inspo/buy-idea';
import { AddTryOnPhoto } from '@/components/try-on-card';
import { TryOnResult } from '@/components/try-on-result';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import {
  type NewLook,
  useLikeNewLook,
  useMakeNewLooks,
  useNewLooks,
  useRetryNewLook,
  useSetDailyLooks,
} from '@/lib/hooks/use-new-looks';
import { useTryOnPhoto } from '@/lib/hooks/use-try-on';

function Look({ look }: { look: NewLook }) {
  const t = useTranslations('inspo.newLooks');
  const like = useLikeNewLook(look.id);
  const retry = useRetryNewLook(look.id);
  const style = t(`styles.${look.style}`);

  return (
    <li className="space-y-3">
      <h3 className="font-semibold">{style}</h3>
      <TryOnResult picture={look} alt={t('pictureAlt', { style })} />
      <ul className="space-y-2" aria-label={t('pieces', { style })}>
        {look.pieces.map((piece) => (
          <BuyIdea key={piece.type} {...piece} />
        ))}
      </ul>
      {look.image_url && (
        <Button
          variant={look.liked ? 'default' : 'outline'}
          size="sm"
          aria-pressed={look.liked}
          aria-label={t('likeLabel', { style })}
          disabled={like.isPending}
          onClick={() => like.mutate(!look.liked)}
        >
          <ThumbsUp className="h-4 w-4 mr-2" aria-hidden="true" />
          {t('like')}
        </Button>
      )}
      {look.status === 'failed' && (
        <Button
          variant="outline"
          size="sm"
          aria-label={t('retryLabel', { style })}
          disabled={retry.isPending}
          onClick={() => retry.mutate()}
        >
          <RotateCcw className="h-4 w-4 mr-2" aria-hidden="true" />
          {t('retry')}
        </Button>
      )}
    </li>
  );
}

function Looks({ looks }: { looks: NewLook[] }) {
  return (
    <ul className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
      {looks.map((look) => (
        <Look key={look.id} look={look} />
      ))}
    </ul>
  );
}

function Today() {
  const t = useTranslations('inspo.newLooks');
  const { data } = useNewLooks(true);
  const make = useMakeNewLooks();
  const setDaily = useSetDailyLooks();
  if (!data) return null;
  const working = data.today.some((look) => look.status === 'working');

  return (
    <div className="space-y-6">
      {data.today.length > 0 && <Looks looks={data.today} />}
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        {!working && (
          <Button onClick={() => make.mutate()} disabled={make.isPending}>
            <Shirt className="h-4 w-4 mr-2" aria-hidden="true" />
            {t(data.today.length > 0 ? 'others' : 'make')}
          </Button>
        )}
        <div className="flex items-center gap-2">
          <Switch
            id="daily-looks"
            checked={data.daily}
            disabled={setDaily.isPending}
            onCheckedChange={(enabled) => setDaily.mutate(enabled)}
          />
          <Label htmlFor="daily-looks">{t('daily')}</Label>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">{t('hint')}</p>
    </div>
  );
}

/** Three new styles a day, on the user. Shows nothing until a ComfyUI server is connected. */
export function NewLooksCard() {
  const t = useTranslations('inspo.newLooks');
  const { data: photo } = useTryOnPhoto();
  if (!photo?.enabled) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent>{photo.image_url ? <Today /> : <AddTryOnPhoto />}</CardContent>
    </Card>
  );
}

/** The card and, below it, the liked looks of earlier days. */
export function NewLooksPanel() {
  const t = useTranslations('inspo.newLooks');
  const { data: photo } = useTryOnPhoto();
  const { data } = useNewLooks(!!photo?.enabled);
  if (!photo) return null;
  if (!photo.enabled) return <p className="text-sm text-muted-foreground">{t('notSetUp')}</p>;
  const today = new Set(data?.today.map((look) => look.id));
  const earlier = data?.liked.filter((look) => !today.has(look.id)) ?? [];

  return (
    <div className="space-y-8">
      <NewLooksCard />
      {earlier.length > 0 && (
        <section className="space-y-4">
          <h2 className="text-lg font-semibold">{t('liked')}</h2>
          <Looks looks={earlier} />
        </section>
      )}
    </div>
  );
}
