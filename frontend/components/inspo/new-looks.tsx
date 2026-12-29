'use client';

import { useId, useState } from 'react';
import { Check, ImagePlus, Loader2, RotateCcw, Shirt, Sparkles, ThumbsUp } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { BuyIdea } from '@/components/inspo/buy-idea';
import type { FullPhotoSource } from '@/components/full-photo';
import { AddTryOnPhoto } from '@/components/try-on-card';
import { TryOnResult } from '@/components/try-on-result';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { useBackCloses } from '@/lib/hooks/use-back-closes';
import {
  type NewLook,
  useLikeNewLook,
  useMakeNewLooks,
  useNewLooks,
  usePutNewLookOnBoard,
  useRetryNewLook,
  useSetDailyLooks,
} from '@/lib/hooks/use-new-looks';
import { useOccasions } from '@/lib/hooks/use-translated-constants';
import { useTryOnPhoto } from '@/lib/hooks/use-try-on';
import type { FeaturedOccasion } from '@/lib/types';

const LOOKS_AT_ONCE = 3;
const ANY = 'any';

function Look({ look, among }: { look: NewLook; among: FullPhotoSource[] }) {
  const t = useTranslations('inspo.newLooks');
  const like = useLikeNewLook(look.id);
  const retry = useRetryNewLook(look.id);
  const board = usePutNewLookOnBoard(look.id);
  const style = t(`styles.${look.style}`);

  return (
    <li className="space-y-3">
      <h3 className="font-semibold">{style}</h3>
      <TryOnResult picture={look} alt={t('pictureAlt', { style })} among={among} />
      <ul className="space-y-2" aria-label={t('pieces', { style })}>
        {look.pieces.map((piece) => (
          <BuyIdea key={piece.type} {...piece} />
        ))}
      </ul>
      {look.image_url && (
        <div className="flex flex-wrap gap-2">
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
          <Button
            variant="outline"
            size="sm"
            aria-label={t(look.on_board ? 'onBoardLabel' : 'toBoardLabel', { style })}
            disabled={look.on_board || board.isPending}
            onClick={() => board.mutate()}
          >
            {look.on_board ? (
              <Check className="h-4 w-4 mr-2" aria-hidden="true" />
            ) : (
              <ImagePlus className="h-4 w-4 mr-2" aria-hidden="true" />
            )}
            {t(look.on_board ? 'onBoard' : 'toBoard')}
          </Button>
        </div>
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
  const t = useTranslations('inspo.newLooks');
  const photos = looks.flatMap(({ image_url, style }) =>
    image_url ? [{ url: image_url, alt: t('pictureAlt', { style: t(`styles.${style}`) }) }] : [],
  );
  return (
    <ul className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
      {looks.map((look) => (
        <Look key={look.id} look={look} among={photos} />
      ))}
    </ul>
  );
}

/** What to look for, and the button that makes three more. */
function AskForLooks({ working, more, choices }: {
  working: boolean;
  more: boolean;
  choices: Record<FeaturedOccasion, string[]>;
}) {
  const t = useTranslations('inspo.newLooks');
  const occasions = useOccasions();
  const make = useMakeNewLooks();
  const [occasion, setOccasion] = useState<FeaturedOccasion>();
  const [style, setStyle] = useState<string>();
  const id = useId();
  const byName = (a: string, b: string) => t(`styles.${a}`).localeCompare(t(`styles.${b}`));
  const styles = Array.from(
    new Set(occasion ? choices[occasion] : Object.values(choices).flat()),
  ).sort(byName);

  const lookFor = (next?: FeaturedOccasion) => {
    setOccasion(next);
    if (next && style && !choices[next].includes(style)) setStyle(undefined);
  };

  return (
    <div className="space-y-4">
      <div className="space-y-2" role="group" aria-labelledby={`${id}-for`}>
        <p id={`${id}-for`} className="text-sm font-medium">{t('lookingFor')}</p>
        <div className="flex flex-wrap gap-2">
          {[{ value: undefined, label: t('anything') }, ...occasions].map(({ value, label }) => (
            <Button
              key={value ?? ANY}
              type="button"
              variant={occasion === value ? 'default' : 'outline'}
              size="sm"
              className="h-9 rounded-full px-4"
              aria-pressed={occasion === value}
              onClick={() => lookFor(value)}
            >
              {label}
            </Button>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-full space-y-2 sm:w-56">
          <Label htmlFor={`${id}-style`}>{t('style')}</Label>
          <Select
            value={style ?? ANY}
            onValueChange={(value) => setStyle(value === ANY ? undefined : value)}
          >
            <SelectTrigger id={`${id}-style`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ANY}>{t('anyStyle')}</SelectItem>
              {styles.map((name) => (
                <SelectItem key={name} value={name}>{t(`styles.${name}`)}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <Button onClick={() => make.mutate({ occasion, style })} disabled={working || make.isPending}>
          {working ? (
            <Loader2 className="h-4 w-4 mr-2 animate-spin" aria-hidden="true" />
          ) : (
            <Shirt className="h-4 w-4 mr-2" aria-hidden="true" />
          )}
          {t(working ? 'making' : more ? 'more' : 'make')}
        </Button>
      </div>
    </div>
  );
}

function Today({ onlyNewest = false }: { onlyNewest?: boolean }) {
  const t = useTranslations('inspo.newLooks');
  const { data } = useNewLooks(true);
  const setDaily = useSetDailyLooks();
  if (!data) return null;
  const looks = onlyNewest ? data.today.slice(0, LOOKS_AT_ONCE) : data.today;

  return (
    <div className="space-y-6">
      <AskForLooks
        working={data.today.some((look) => look.status === 'working')}
        more={looks.length > 0}
        choices={data.choices}
      />
      {looks.length > 0 && <Looks looks={looks} />}
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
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

/** New styles on the user. Shows nothing until a ComfyUI server is connected. */
export function NewLooksCard({ onlyNewest }: { onlyNewest?: boolean }) {
  const t = useTranslations('inspo.newLooks');
  const { data: photo } = useTryOnPhoto();
  if (!photo?.enabled) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">{t('title')}</CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent>{photo.image_url ? <Today onlyNewest={onlyNewest} /> : <AddTryOnPhoto />}</CardContent>
    </Card>
  );
}

/** On the board: opens the looks of today, to ask for more and to choose which ones to keep. */
export function MoreLooksButton() {
  const t = useTranslations('inspo.newLooks');
  const [open, setOpen] = useState(false);
  const { data: photo } = useTryOnPhoto();
  const { data } = useNewLooks(!!photo?.enabled && !!photo.image_url);
  useBackCloses(open, () => setOpen(false));
  if (!photo?.enabled) return null;
  const today = data?.today ?? [];
  const working = today.some((look) => look.status === 'working');
  const toChoose = today.filter((l) => l.status === 'ready' && !l.on_board && !l.liked).length;

  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        {working ? (
          <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
        ) : (
          <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
        )}
        {working ? t('making') : toChoose ? t('toChoose', { count: toChoose }) : t('open')}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-5xl">
          <DialogHeader>
            <DialogTitle>{t('title')}</DialogTitle>
            <DialogDescription>{t('description')}</DialogDescription>
          </DialogHeader>
          {photo.image_url ? <Today /> : <AddTryOnPhoto />}
        </DialogContent>
      </Dialog>
    </>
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
