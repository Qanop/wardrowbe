'use client';

import { useState } from 'react';
import Image from 'next/image';
import { Trash2, User } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { AddTryOnPhoto } from '@/components/try-on-card';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useDeleteTryOnPhoto, useTryOnPhoto } from '@/lib/hooks/use-try-on';

function Photo({ url }: { url: string }) {
  const t = useTranslations('settings.myPhoto');
  const to = useTranslations('outfits.tryOn');
  const forget = useDeleteTryOnPhoto();
  const [replacing, setReplacing] = useState(false);

  return (
    <div className="flex flex-col gap-6 sm:flex-row">
      <div className="relative w-40 shrink-0 aspect-[3/4] rounded-lg overflow-hidden border bg-muted">
        <Image src={url} alt={t('alt')} fill className="object-contain" sizes="160px" />
      </div>
      <div className="space-y-3">
        {replacing ? (
          <AddTryOnPhoto />
        ) : (
          <Button variant="outline" onClick={() => setReplacing(true)}>
            {t('replace')}
          </Button>
        )}
        <Button
          variant="ghost"
          className="flex text-destructive hover:text-destructive"
          disabled={forget.isPending}
          onClick={() => {
            if (confirm(to('deletePhotoConfirm'))) forget.mutate();
          }}
        >
          <Trash2 className="h-4 w-4 mr-2" aria-hidden="true" />
          {to('deletePhoto')}
        </Button>
      </div>
    </div>
  );
}

/** The one photo every picture of the user is made from. Shows nothing until a ComfyUI is connected. */
export function MyPhotoCard() {
  const t = useTranslations('settings.myPhoto');
  const { data: photo } = useTryOnPhoto();
  if (!photo?.enabled) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <User className="h-5 w-5" aria-hidden="true" />
          {t('title')}
        </CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent>
        {photo.image_url ? <Photo key={photo.image_url} url={photo.image_url} /> : <AddTryOnPhoto />}
      </CardContent>
    </Card>
  );
}
