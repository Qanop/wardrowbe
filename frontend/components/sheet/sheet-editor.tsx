'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useQueryClient } from '@tanstack/react-query';
import { Download, Loader2, Printer } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { CheatSheet } from '@/components/sheet/cheat-sheet';
import { PackingList } from '@/components/sheet/packing-list';
import { ItemPicker } from '@/components/shared/item-picker';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { usePickedItems, usePlannedOutfits } from '@/lib/hooks/use-sheet';
import { useRoleLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import {
  MAX_SHEET_DAYS,
  groupByRole,
  isSheetRange,
  type SheetContent,
  type SheetPiece,
} from '@/lib/outfits/sheet';
import { renderSheet } from '@/lib/outfits/sheet-canvas';
import { loadSheet, saveSheet, type SheetState } from '@/lib/outfits/sheet-storage';
import type { Item, OutfitItem } from '@/lib/types';
import { formatDate, parseDateString } from '@/lib/utils';

interface SheetEditorProps {
  userId: string;
  today: string;
}

export function SheetEditor({ userId, today }: SheetEditorProps) {
  const t = useTranslations('sheet');
  const tc = useTranslations('common');
  const locale = useLocale();
  const queryClient = useQueryClient();
  const aiUiEnabled = useAiUiEnabled();
  const typeLabel = useTypeLabel();
  const roleLabel = useRoleLabel();
  const outfitTitle = useOutfitTitle();
  const [sheet, setSheet] = useState<SheetState>(() => loadSheet(userId, today));
  // Kept apart from the sheet, which only takes a range once both days fit together.
  const [range, setRange] = useState({ from: sheet.from, to: sheet.to });
  const [downloading, setDownloading] = useState(false);

  useEffect(() => saveSheet(userId, sheet), [userId, sheet]);

  const change = (part: Partial<SheetState>) => setSheet((current) => ({ ...current, ...part }));

  const changeRange = (part: Partial<typeof range>) => {
    const next = { ...range, ...part };
    setRange(next);
    if (isSheetRange(next.from, next.to)) change(next);
  };

  const togglePiece = (item: Item) => {
    queryClient.setQueryData(queryKeys.item(item.id), item);
    change({
      picked: sheet.picked.includes(item.id)
        ? sheet.picked.filter((id) => id !== item.id)
        : [...sheet.picked, item.id],
    });
  };

  const fromPlan = sheet.source === 'plan';
  const planned = usePlannedOutfits(sheet.from, sheet.to);
  const picked = usePickedItems(sheet.picked);
  const { isPending, isError, refetch } = fromPlan ? planned : picked;

  const toPiece = (item: Item | OutfitItem): SheetPiece => ({
    id: item.id,
    name: item.name || typeLabel(item.type),
    photo: item.thumbnail_url || item.image_url || null,
  });
  const items: (Item | OutfitItem)[] = fromPlan
    ? planned.outfits.flatMap((outfit) => outfit.items)
    : picked.items;
  const dates = new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long' }).formatRange(
    parseDateString(sheet.from),
    parseDateString(sheet.to),
  );
  const defaultTitle = fromPlan ? dates : t('defaultTitle');
  const content: SheetContent = {
    title: sheet.title.trim() || defaultTitle,
    description: sheet.description.trim(),
    groups: groupByRole(items).map((group) => ({
      label: group.role ? roleLabel(group.role) : t('otherPieces'),
      pieces: group.items.map(toPiece),
    })),
    outfitsLabel: t('outfits'),
    outfits: fromPlan
      ? planned.outfits.map((outfit) => ({
          id: outfit.id,
          day: formatDate(outfit.scheduled_for!, locale, {
            weekday: 'long',
            day: 'numeric',
            month: 'long',
          }),
          title: outfitTitle(outfit),
          pieces: outfit.items.map(toPiece),
        }))
      : [],
  };
  const pieces = content.groups.flatMap((group) => group.pieces);
  const ready = !isPending && !isError && pieces.length > 0;

  const download = async () => {
    setDownloading(true);
    try {
      const { png, missingPhotos } = await renderSheet(content);
      const url = URL.createObjectURL(png);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${content.title.replace(/[\\/:*?"<>|]+/g, '-')}.png`;
      link.click();
      // Some browsers resolve the blob URL after click() returns, so it is freed a moment later.
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      if (missingPhotos > 0) toast.warning(t('missingPhotos', { count: missingPhotos }));
    } catch {
      toast.error(t('downloadFailed'));
    } finally {
      setDownloading(false);
    }
  };

  let body;
  if (isError) {
    body = (
      <Alert>
        <AlertDescription className="space-y-3">
          <p>{t('loadFailed')}</p>
          <Button variant="outline" size="sm" onClick={() => refetch()}>
            {tc('tryAgain')}
          </Button>
        </AlertDescription>
      </Alert>
    );
  } else if (isPending) {
    body = <Skeleton className="h-96 w-full" />;
  } else if (pieces.length === 0) {
    body = (
      <Alert>
        <AlertDescription className="space-y-3">
          <p>{t(fromPlan ? 'emptyPlan' : 'emptyPick')}</p>
          {fromPlan && aiUiEnabled && (
            <Button asChild variant="outline" size="sm">
              <Link href="/dashboard/plan">{t('openPlan')}</Link>
            </Button>
          )}
        </AlertDescription>
      </Alert>
    );
  } else {
    body = <CheatSheet content={content} />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4 print:hidden">
        <div className="max-w-2xl">
          <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
          <p className="text-muted-foreground">{t('subtitle')}</p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button variant="outline" onClick={() => window.print()} disabled={!ready}>
            <Printer className="mr-2 h-4 w-4" aria-hidden="true" />
            {t('print')}
          </Button>
          <Button onClick={download} disabled={!ready || downloading}>
            {downloading ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <Download className="mr-2 h-4 w-4" aria-hidden="true" />
            )}
            {t('download')}
          </Button>
        </div>
      </div>

      <div className="space-y-4 print:hidden">
        <Tabs
          value={sheet.source}
          onValueChange={(source) => change({ source: source as SheetState['source'] })}
        >
          <TabsList>
            <TabsTrigger value="plan">{t('fromPlan')}</TabsTrigger>
            <TabsTrigger value="pick">{t('byHand')}</TabsTrigger>
          </TabsList>
          <TabsContent value="plan" className="space-y-2">
            <div className="flex flex-wrap gap-4">
              <div className="space-y-2">
                <Label htmlFor="sheet-from">{t('from')}</Label>
                <Input
                  id="sheet-from"
                  type="date"
                  value={range.from}
                  onChange={(event) => changeRange({ from: event.target.value })}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="sheet-to">{t('to')}</Label>
                <Input
                  id="sheet-to"
                  type="date"
                  value={range.to}
                  onChange={(event) => changeRange({ to: event.target.value })}
                />
              </div>
            </div>
            {!isSheetRange(range.from, range.to) && (
              <p role="alert" className="text-sm text-destructive">
                {t('invalidRange', { max: MAX_SHEET_DAYS })}
              </p>
            )}
          </TabsContent>
          <TabsContent value="pick">
            <ItemPicker
              selectedIds={new Set(sheet.picked)}
              onToggle={togglePiece}
              hideNeedsWash={false}
            />
          </TabsContent>
        </Tabs>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="sheet-title">{t('sheetTitle')}</Label>
            <Input
              id="sheet-title"
              value={sheet.title}
              placeholder={defaultTitle}
              maxLength={80}
              onChange={(event) => change({ title: event.target.value })}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="sheet-description">{t('sheetDescription')}</Label>
            <Input
              id="sheet-description"
              value={sheet.description}
              maxLength={200}
              onChange={(event) => change({ description: event.target.value })}
            />
          </div>
        </div>
      </div>

      {body}

      <PackingList
        pieces={ready ? pieces : []}
        packed={sheet.packed}
        extras={sheet.extras}
        onChange={change}
      />
    </div>
  );
}
