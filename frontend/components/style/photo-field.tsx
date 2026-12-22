'use client';

import { useEffect, useId, useState } from 'react';
import { Camera } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { ACCEPTED_IMAGE_INPUT } from '@/lib/image-types';
import { cn } from '@/lib/utils';

interface PhotoFieldProps {
  file: File | null;
  onChange: (file: File) => void;
  label: string;
  disabled?: boolean;
}

/** One photo with a preview. A plain file input, so phones offer their camera. */
export function PhotoField({ file, onChange, label, disabled }: PhotoFieldProps) {
  const t = useTranslations('style');
  const inputId = useId();
  const [preview, setPreview] = useState<string | null>(null);

  useEffect(() => {
    if (!file) {
      setPreview(null);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  return (
    <div className="space-y-2">
      <label
        htmlFor={inputId}
        className={cn(
          'relative flex aspect-[3/4] w-full max-w-xs cursor-pointer flex-col items-center justify-center gap-2 overflow-hidden rounded-lg border-2 border-dashed p-4 text-center transition-colors',
          'focus-within:ring-2 focus-within:ring-ring hover:bg-muted/50',
          disabled && 'pointer-events-none opacity-60'
        )}
      >
        <Camera className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
        <span className="text-sm font-medium">{label}</span>
        {file && <span className="max-w-full truncate text-xs text-muted-foreground">{file.name}</span>}
        {preview && (
          // Browsers that cannot draw HEIC hide the image and leave the file name showing.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            key={preview}
            src={preview}
            alt=""
            className="absolute inset-0 h-full w-full bg-background object-contain"
            onError={(event) => {
              event.currentTarget.hidden = true;
            }}
          />
        )}
        <input
          id={inputId}
          type="file"
          accept={ACCEPTED_IMAGE_INPUT}
          disabled={disabled}
          className="sr-only"
          onChange={(event) => {
            const picked = event.target.files?.[0];
            if (picked) onChange(picked);
            // Lets the same file be picked again.
            event.target.value = '';
          }}
        />
      </label>
      <p className="max-w-xs text-xs text-muted-foreground">{t('photoPrivacy')}</p>
    </div>
  );
}
