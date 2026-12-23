'use client';

import { useRef, useState } from 'react';
import Image from 'next/image';
import { Loader2, Sparkles, Trash2, Upload } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { AnalysisFailureReason } from '@/components/analysis-failure-reason';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  TRY_ON_POSES,
  type TryOnPose,
  useDeleteTryOnPhoto,
  useDeleteTryOnPicture,
  useMakeTryOnPicture,
  useSetTryOnPhoto,
  useTryOnEnabled,
  useTryOnPhoto,
  useTryOnPicture,
} from '@/lib/hooks/use-try-on';
import { ACCEPTED_IMAGE_INPUT } from '@/lib/image-types';

function AddPhoto() {
  const t = useTranslations('outfits.tryOn');
  const input = useRef<HTMLInputElement>(null);
  const [confirmed, setConfirmed] = useState(false);
  const setPhoto = useSetTryOnPhoto();

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">{t('intro')}</p>
      <div className="flex items-center gap-2">
        <Checkbox
          id="try-on-confirm"
          checked={confirmed}
          onCheckedChange={(checked) => setConfirmed(checked === true)}
        />
        <Label htmlFor="try-on-confirm">{t('confirm')}</Label>
      </div>
      <input
        ref={input}
        type="file"
        accept={ACCEPTED_IMAGE_INPUT}
        className="hidden"
        aria-label={t('addPhoto')}
        disabled={!confirmed}
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = '';
          if (file) setPhoto.mutate(file);
        }}
      />
      <Button
        variant="outline"
        disabled={!confirmed || setPhoto.isPending}
        onClick={() => input.current?.click()}
      >
        {setPhoto.isPending ? (
          <Loader2 className="h-4 w-4 mr-2 animate-spin" />
        ) : (
          <Upload className="h-4 w-4 mr-2" />
        )}
        {t('addPhoto')}
      </Button>
    </div>
  );
}

function Picture({ outfitId }: { outfitId: string }) {
  const t = useTranslations('outfits.tryOn');
  const { data: picture } = useTryOnPicture(outfitId);
  const make = useMakeTryOnPicture(outfitId);
  const remove = useDeleteTryOnPicture(outfitId);
  const forget = useDeleteTryOnPhoto();
  const [pose, setPose] = useState<TryOnPose>('photo');
  if (!picture) return null;
  const working = picture.status === 'working';

  return (
    <div className="space-y-3">
      {picture.image_url && (
        <div className="relative w-full max-w-sm aspect-[3/4] rounded-lg overflow-hidden border bg-muted">
          <Image
            src={picture.image_url}
            alt={t('pictureAlt')}
            fill
            className="object-contain"
            sizes="(max-width: 640px) 100vw, 384px"
          />
        </div>
      )}
      {picture.image_url && <p className="text-xs text-muted-foreground">{t('generated')}</p>}
      <div role="status">
        {working && (
          <p className="flex items-center text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 mr-2 shrink-0 animate-spin" />
            {t('working')}
          </p>
        )}
        {picture.status === 'failed' && (
          <AnalysisFailureReason
            code={picture.error_code}
            fallback={t('failed')}
            className="text-sm text-destructive"
          />
        )}
      </div>
      {!working && (
        <div className="space-y-1.5">
          <Label htmlFor="try-on-pose">{t('pose')}</Label>
          <Select value={pose} onValueChange={(value) => setPose(value as TryOnPose)}>
            <SelectTrigger id="try-on-pose" className="w-full max-w-sm">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {TRY_ON_POSES.map((name) => (
                <SelectItem key={name} value={name}>
                  {t(`poses.${name}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {pose === 'back' && <p className="text-xs text-muted-foreground">{t('backHint')}</p>}
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {!working && (
          <Button onClick={() => make.mutate(pose)} disabled={make.isPending}>
            <Sparkles className="h-4 w-4 mr-2" />
            {t(picture.image_url ? 'again' : 'make')}
          </Button>
        )}
        {picture.status !== 'none' && (
          <Button variant="outline" onClick={() => remove.mutate()} disabled={remove.isPending}>
            {t(working ? 'stop' : 'deletePicture')}
          </Button>
        )}
        <Button
          variant="ghost"
          className="text-destructive hover:text-destructive"
          disabled={forget.isPending}
          onClick={() => {
            if (confirm(t('deletePhotoConfirm'))) forget.mutate();
          }}
        >
          <Trash2 className="h-4 w-4 mr-2" />
          {t('deletePhoto')}
        </Button>
      </div>
    </div>
  );
}

function TryOn({ outfitId }: { outfitId: string }) {
  const t = useTranslations('outfits.tryOn');
  const { data: photo } = useTryOnPhoto();
  if (!photo) return null;

  return (
    <Card>
      <CardContent className="p-4">
        <h2 className="text-sm font-semibold text-muted-foreground mb-3 uppercase tracking-wide">
          {t('title')}
        </h2>
        {photo.image_url ? <Picture outfitId={outfitId} /> : <AddPhoto />}
      </CardContent>
    </Card>
  );
}

/** Shows nothing until the operator has connected a ComfyUI server. */
export function TryOnCard({ outfitId }: { outfitId: string }) {
  return useTryOnEnabled() ? <TryOn outfitId={outfitId} /> : null;
}
