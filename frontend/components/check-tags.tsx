'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowLeft, Check, Loader2, Tags } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { OpensFullPhoto } from '@/components/full-photo';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { colorSwatch } from '@/lib/colors';
import { useDescribeError } from '@/lib/errors';
import { type DoubtfulTags, useDoubtfulTags, useUpdateItem } from '@/lib/hooks/use-items';
import { useColorLabel, usePatternLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';

const KINDS = ['color', 'pattern'] as const;
type Kind = (typeof KINDS)[number];

/** On the wardrobe page while there are tags to check. */
export function CheckTagsButton() {
  const t = useTranslations('wardrobe.checkTags');
  const { data: items } = useDoubtfulTags();
  if (!items?.length) return null;

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <Button size="sm" variant="secondary" asChild>
        <Link href="/dashboard/wardrobe/check-tags">
          <Tags className="h-4 w-4 mr-2" aria-hidden="true" />
          {t('open', { count: items.length })}
        </Link>
      </Button>
      <p className="text-xs text-muted-foreground">{t('hint')}</p>
    </div>
  );
}

/** Saves as soon as every doubt about the item is answered. */
function DoubtfulItem({ item }: { item: DoubtfulTags }) {
  const t = useTranslations('wardrobe.checkTags');
  const router = useRouter();
  const describeError = useDescribeError();
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const patternLabel = usePatternLabel();
  const update = useUpdateItem();
  const [answers, setAnswers] = useState<Partial<Record<Kind, string>>>({});
  const name = item.name || typeLabel(item.type);
  const itemPage = `/dashboard/wardrobe?item=${item.id}`;
  const label = { color: colorLabel, pattern: patternLabel };

  const answer = async (kind: Kind, value: string) => {
    const now = { ...answers, [kind]: value };
    setAnswers(now);
    if (KINDS.some((each) => item[each] && !now[each])) return;
    try {
      await update.mutateAsync({
        id: item.id,
        data: {
          ...(now.color && { primary_color: now.color }),
          ...(now.pattern && { tags: { pattern: now.pattern } }),
        },
      });
      toast.success(t('saved', { name }), {
        action: { label: t('openItem'), onClick: () => router.push(itemPage) },
      });
    } catch (error) {
      setAnswers({});
      toast.error(describeError(error, t('failed')));
    }
  };

  // Saved; the list without it is on its way.
  if (update.isSuccess) return null;

  return (
    <Card>
      <CardContent className="flex h-full flex-col gap-3 p-4">
        <OpensFullPhoto url={item.image_url} alt={name} className="block w-full">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={item.medium_url ?? item.image_url}
            alt={name}
            loading="lazy"
            className="h-64 w-full rounded-md bg-muted object-contain"
          />
        </OpensFullPhoto>
        <div className="space-y-1">
          <h2 className="font-medium">{name}</h2>
          <p className="text-sm text-muted-foreground">
            {t('wrote', { text: item.description ?? '' })}
          </p>
        </div>
        {KINDS.map((kind) => {
          const doubt = item[kind];
          if (!doubt) return null;
          const [tag, described] = doubt;
          return (
            <fieldset key={kind} disabled={update.isPending} className="space-y-2">
              <legend className="text-sm font-medium">{t(kind)}</legend>
              <div className="grid grid-cols-2 gap-2">
                {[described, tag].map((value) => (
                  <Button
                    key={value}
                    variant={answers[kind] === value ? 'default' : 'outline'}
                    aria-pressed={answers[kind] === value}
                    className="h-auto min-w-0 flex-col gap-1 whitespace-normal px-2 py-2"
                    onClick={() => answer(kind, value)}
                  >
                    <span className="flex items-center gap-2">
                      {kind === 'color' && (
                        <span
                          className="h-4 w-4 shrink-0 rounded-full border"
                          style={{ backgroundColor: colorSwatch(value) }}
                          aria-hidden="true"
                        />
                      )}
                      {label[kind](value)}
                    </span>
                    <span className="text-xs font-normal opacity-70">
                      {t(value === tag ? 'tag' : 'described')}
                    </span>
                  </Button>
                ))}
              </div>
            </fieldset>
          );
        })}
        <div className="mt-auto flex items-center justify-between">
          <Button variant="link" size="sm" className="h-auto p-0" asChild>
            <Link href={itemPage}>{t('other')}</Link>
          </Button>
          {update.isPending && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
        </div>
      </CardContent>
    </Card>
  );
}

export function CheckTags() {
  const t = useTranslations('wardrobe.checkTags');
  const tc = useTranslations('common');
  const { data: items, isError, refetch } = useDoubtfulTags();

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <Button variant="ghost" size="sm" className="-ml-3" asChild>
          <Link href="/dashboard/wardrobe">
            <ArrowLeft className="h-4 w-4 mr-2" aria-hidden="true" />
            {t('back')}
          </Link>
        </Button>
        <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
        {!!items?.length && <p className="text-muted-foreground">{t('subtitle')}</p>}
      </div>
      {items === undefined ? (
        isError ? (
          <div className="space-y-3">
            <p>{t('loadFailed')}</p>
            <Button variant="outline" onClick={() => refetch()}>{tc('tryAgain')}</Button>
          </div>
        ) : (
          <Skeleton className="h-96 w-full" />
        )
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center gap-2 py-16 text-center">
          <Check className="h-10 w-10 text-muted-foreground" aria-hidden="true" />
          <h2 className="text-lg font-semibold">{t('doneTitle')}</h2>
          <p className="text-muted-foreground">{t('doneText')}</p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {items.map((item) => (
            <DoubtfulItem key={item.id} item={item} />
          ))}
        </div>
      )}
    </div>
  );
}
