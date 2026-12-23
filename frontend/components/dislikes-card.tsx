'use client';

import Image from 'next/image';
import Link from 'next/link';
import { Shirt, ThumbsDown } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useDescribeError } from '@/lib/errors';
import { useDislikes, useForgetDislike, type DislikedItem } from '@/lib/hooks/use-learning';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';

/** Pieces and combinations the user named when dismissing outfits. */
export function DislikesCard() {
  const t = useTranslations('learning.dislikes');
  const typeLabel = useTypeLabel();
  const describeError = useDescribeError();
  const { data } = useDislikes();
  const forget = useForgetDislike();

  const entries: DislikedItem[][] = [...(data?.pieces ?? []).map((item) => [item]), ...(data?.pairs ?? [])];
  if (entries.length === 0) return null;

  const handleForget = async (items: DislikedItem[]) => {
    try {
      await forget.mutateAsync(items.map((item) => item.id));
      toast.success(t('forgotten'));
    } catch (error) {
      toast.error(describeError(error, t('forgetFailed')));
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ThumbsDown className="h-5 w-5" />
          {t('title')}
        </CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="grid gap-3 md:grid-cols-2">
          {entries.map((items) => {
            const names = items.map((item) => item.name || typeLabel(item.type)).join(' + ');
            return (
              <li
                key={items.map((item) => item.id).join('+')}
                className="flex items-center gap-3 rounded-lg bg-muted/50 p-3"
              >
                {items.map((item) => (
                  <Link
                    key={item.id}
                    href={`/dashboard/wardrobe?item=${item.id}`}
                    aria-label={item.name || typeLabel(item.type)}
                    className="relative h-12 w-12 flex-shrink-0 overflow-hidden rounded bg-background ring-primary transition-all hover:ring-2"
                  >
                    {item.thumbnail_url ? (
                      <Image src={item.thumbnail_url} alt="" fill className="object-cover" sizes="48px" />
                    ) : (
                      <span className="flex h-full w-full items-center justify-center">
                        <Shirt className="h-6 w-6 text-muted-foreground" />
                      </span>
                    )}
                  </Link>
                ))}
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-sm font-medium">{names}</p>
                  <p className="text-xs text-muted-foreground">
                    {items.length === 1 ? t('piece') : t('pair')}
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={forget.isPending}
                  aria-label={t('forgetLabel', { names })}
                  onClick={() => handleForget(items)}
                >
                  {t('forget')}
                </Button>
              </li>
            );
          })}
        </ul>
      </CardContent>
    </Card>
  );
}
