'use client';

import { type ReactNode, useEffect, useRef, useState } from 'react';
import Image from 'next/image';
import { Loader2, Maximize2, RotateCcw, Shirt } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { ComparePhotos } from '@/components/compare-photos';
import { AnalysisFailureReason } from '@/components/analysis-failure-reason';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { useDescribeError } from '@/lib/errors';
import {
  canBeIroned,
  MAX_CORRECTIONS_LENGTH,
  useDeleteIronedVersions,
  useIronedVersions,
  useIronItem,
  useTakeIronedVersion,
} from '@/lib/hooks/use-ironing';
import { useTryOnPhoto } from '@/lib/hooks/use-try-on';
import type { Item } from '@/lib/types';

const VERSIONS = 3;

// Clothes are taller than wide. The limit keeps the buttons below on the screen.
const FRAME = 'w-full aspect-[3/4] md:max-h-[55dvh] rounded-lg border';

function Placeholder({ label, starting }: { label: string; starting: boolean }) {
  return (
    <li className="space-y-2 text-muted-foreground">
      <h3 className="text-sm font-medium">{label}</h3>
      <div className={`${FRAME} border-dashed bg-muted/30 flex items-center justify-center`}>
        {starting ? (
          <Loader2 className="h-6 w-6 animate-spin" aria-hidden="true" />
        ) : (
          <Shirt className="h-10 w-10 opacity-30" aria-hidden="true" />
        )}
      </div>
    </li>
  );
}

function Picture({ url, label, onEnlarge, children }: {
  url?: string | null;
  label: string;
  onEnlarge: () => void;
  children?: ReactNode;
}) {
  const t = useTranslations('wardrobe.ironing');
  const frame = `${FRAME} relative overflow-hidden bg-white flex items-center justify-center p-3`;
  return (
    <li className="space-y-2">
      <h3 className="text-sm font-medium">{label}</h3>
      {url ? (
        <button
          type="button"
          className={`${frame} cursor-zoom-in`}
          aria-label={t('enlarge', { label })}
          onClick={onEnlarge}
        >
          <Image src={url} alt="" fill className="object-contain" sizes="(max-width: 768px) 50vw, 20vw" />
          <Maximize2
            className="absolute bottom-1.5 right-1.5 h-6 w-6 rounded bg-black/50 p-1 text-white"
            aria-hidden="true"
          />
        </button>
      ) : (
        <div className={frame}>{children}</div>
      )}
      {url && children}
    </li>
  );
}

function IronDialog({ item, onClose }: { item: Item; onClose: () => void }) {
  const t = useTranslations('wardrobe.ironing');
  const describeError = useDescribeError();
  const { data, isPending, isSuccess, isFetchedAfterMount } = useIronedVersions(item.id);
  const iron = useIronItem(item.id);
  const take = useTakeIronedVersion(item.id);
  const discard = useDeleteIronedVersions(item.id);
  const [enlarged, setEnlarged] = useState<string | null>(null);
  const [corrections, setCorrections] = useState('');
  const versions = data?.versions ?? [];
  const finished = versions.flatMap((version, index) =>
    version.image_url
      ? [
          {
            id: version.id,
            url: version.image_url,
            label: t('version', { number: index + 1 }),
            useLabel: t('useLabel', { number: index + 1 }),
          },
        ]
      : []
  );
  const working = versions.some((version) => version.status === 'working');
  const away = versions.some((version) => version.status === 'working' && version.error_code);
  const busy = iron.isPending || take.isPending || discard.isPending;
  const showError = (error: unknown) => {
    toast.error(describeError(error, t('failed')));
  };

  // Opening this is the request to iron. Only an answer from now can tell that there is nothing
  // to choose from: starting again would replace versions made meanwhile.
  const checked = useRef(false);
  const { mutate: start } = iron;
  useEffect(() => {
    if (checked.current || !isSuccess || !isFetchedAfterMount) return;
    checked.current = true;
    if (data.versions.length === 0) {
      start(undefined, {
        onError: (error) => {
          toast.error(describeError(error, t('failed')));
        },
      });
    }
  }, [data, isSuccess, isFetchedAfterMount, start, describeError, t]);

  const use = (versionId: string) =>
    take.mutate(versionId, {
      onSuccess: () => {
        toast.success(t('used'));
        onClose();
      },
      onError: showError,
    });

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:w-[80vw] sm:max-w-[1800px] max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t('title')}</DialogTitle>
          <DialogDescription>{t('description')}</DialogDescription>
        </DialogHeader>
        <ul className="grid gap-4 grid-cols-2 md:grid-cols-4">
          <Picture
            url={item.image_url}
            label={t('original')}
            onEnlarge={() => setEnlarged(finished[0]?.id ?? item.id)}
          />
          {versions.length === 0 &&
            Array.from({ length: VERSIONS }, (_, index) => (
              <Placeholder
                key={index}
                label={t('version', { number: index + 1 })}
                starting={iron.isPending}
              />
            ))}
          {versions.map((version, index) => {
            const number = index + 1;
            return (
              <Picture
                key={version.id}
                url={version.image_url}
                label={t('version', { number })}
                onEnlarge={() => setEnlarged(version.id)}
              >
                {version.status === 'working' && (
                  <Loader2
                    className="h-6 w-6 animate-spin text-neutral-500"
                    aria-hidden="true"
                  />
                )}
                {version.status === 'failed' && (
                  <AnalysisFailureReason
                    code={version.error_code}
                    fallback={t('failed')}
                    className="text-sm text-center text-red-700"
                  />
                )}
                {version.status === 'ready' && (
                  <Button
                    size="sm"
                    className="w-full h-auto min-h-9 whitespace-normal"
                    aria-label={t('useLabel', { number })}
                    disabled={busy}
                    onClick={() => use(version.id)}
                  >
                    {t('use')}
                  </Button>
                )}
              </Picture>
            );
          })}
        </ul>
        <p role="status" className="text-sm text-muted-foreground empty:hidden">
          {(working || iron.isPending) && t(away ? 'waiting' : 'working')}
        </p>
        <p className="text-xs text-muted-foreground">{t('hint')}</p>
        <DialogFooter className="gap-2 sm:space-x-0 sm:items-end">
          {versions.length > 0 && !working && !iron.isPending && (
            // The footer runs from bottom to top on a phone.
            <div className="order-last sm:order-none flex-1 space-y-1.5">
              <Label htmlFor="ironing-corrections">{t('corrections')}</Label>
              <Textarea
                id="ironing-corrections"
                rows={3}
                maxLength={MAX_CORRECTIONS_LENGTH}
                value={corrections}
                onChange={(e) => setCorrections(e.target.value)}
                placeholder={t('correctionsPlaceholder')}
                className="min-h-0"
              />
            </div>
          )}
          {versions.length > 0 && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => discard.mutate(undefined, { onSuccess: onClose, onError: showError })}
            >
              {t('keep')}
            </Button>
          )}
          {!working && !isPending && !iron.isPending && (
            <Button
              variant={versions.length > 0 ? 'outline' : 'default'}
              disabled={busy}
              onClick={() => iron.mutate(corrections.trim() || undefined, { onError: showError })}
            >
              {versions.length > 0 ? (
                <RotateCcw className="h-4 w-4 mr-2" aria-hidden="true" />
              ) : (
                <Shirt className="h-4 w-4 mr-2" aria-hidden="true" />
              )}
              {t(versions.length > 0 ? 'retry' : 'start')}
            </Button>
          )}
        </DialogFooter>
        {enlarged && item.image_url && (
          <ComparePhotos
            original={{ url: item.image_url, label: t('original') }}
            others={finished}
            shown={enlarged}
            onShow={setEnlarged}
            onUse={use}
            busy={busy}
            onClose={() => setEnlarged(null)}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Smooth versions of the item's photo to choose from. Shows nothing until a ComfyUI is connected. */
export function IronPhotoButton({ item, compact = false }: { item: Item; compact?: boolean }) {
  const t = useTranslations('wardrobe.ironing');
  const { data: photo } = useTryOnPhoto();
  const [open, setOpen] = useState(false);
  if (!photo?.enabled || !item.image_url || item.is_archived || !canBeIroned(item.type)) {
    return null;
  }

  return (
    <>
      <Button
        {...(compact
          ? { variant: 'ghost', size: 'icon', title: t('action'), 'aria-label': t('action') }
          : { variant: 'outline', size: 'sm', className: 'w-full' })}
        onClick={() => setOpen(true)}
        disabled={item.status === 'processing'}
      >
        <Shirt className={compact ? 'h-5 w-5' : 'h-4 w-4 mr-2'} aria-hidden="true" />
        {!compact && t('action')}
      </Button>
      {open && <IronDialog item={item} onClose={() => setOpen(false)} />}
    </>
  );
}
