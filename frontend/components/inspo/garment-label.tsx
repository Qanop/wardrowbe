'use client';

import { useFormatter, useTranslations } from 'next-intl';
import { colorSwatch } from '@/lib/colors';
import type { MirrorGarment } from '@/lib/hooks/use-style';
import {
  useColorLabel,
  usePatternLabel,
  useSubtypeLabel,
  useTypeLabel,
} from '@/lib/hooks/use-translated-constants';

type Garment = Pick<MirrorGarment, 'type' | 'color' | 'pattern'> & { subtype?: string | null };

/** "Shirt (Blue, Striped)" */
export function useGarmentName() {
  const t = useTranslations('inspo');
  const format = useFormatter();
  const typeLabel = useTypeLabel();
  const subtypeLabel = useSubtypeLabel();
  const colorLabel = useColorLabel();
  const patternLabel = usePatternLabel();

  return ({ type, color, pattern, subtype }: Garment) => {
    const details = [
      subtype && subtypeLabel(subtype),
      color && colorLabel(color),
      pattern && pattern !== 'solid' && patternLabel(pattern),
    ].filter((detail): detail is string => !!detail);
    if (details.length === 0) return typeLabel(type);
    return t('garment', { type: typeLabel(type), details: format.list(details, { type: 'unit' }) });
  };
}

export function GarmentLabel({ garment }: { garment: Garment }) {
  const garmentName = useGarmentName();
  return (
    <span className="flex items-center gap-2 text-sm font-medium">
      {garment.color && (
        <span
          className="h-3 w-3 shrink-0 rounded-full border"
          style={{ backgroundColor: colorSwatch(garment.color) }}
          aria-hidden="true"
        />
      )}
      {garmentName(garment)}
    </span>
  );
}
