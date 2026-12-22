'use client';

import { CheckCircle2, Lightbulb } from 'lucide-react';
import { useFormatter, useTranslations } from 'next-intl';
import { StyleItems } from '@/components/style/style-items';
import type { MirrorFinding, StyleItem } from '@/lib/hooks/use-style';

interface FindingProps {
  finding: MirrorFinding;
  garments: string[];
  /** Makes the swaps buttons that call this instead of links to the item. */
  onSwap?: (item: StyleItem) => void;
}

export function Finding({ finding, garments, onSwap }: FindingProps) {
  const t = useTranslations('style.mirror');
  const format = useFormatter();
  const works = finding.tone === 'works';
  const Icon = works ? CheckCircle2 : Lightbulb;
  const names = finding.garments.map((index) => garments[index]).filter(Boolean);

  return (
    <li className="space-y-3 rounded-lg border p-4">
      <div className="flex gap-3">
        <Icon
          className={`mt-0.5 h-5 w-5 shrink-0 ${works ? 'text-green-600' : 'text-amber-500'}`}
          aria-hidden="true"
        />
        <div className="space-y-1">
          <h4 className="font-medium">{t(`findings.${finding.code}.title`)}</h4>
          <p className="text-sm text-muted-foreground">{t(`findings.${finding.code}.body`)}</p>
          {names.length > 0 && <p className="text-sm">{format.list(names)}</p>}
        </div>
      </div>
      {finding.swaps.length > 0 && (
        <div className="space-y-2 pl-8">
          <p className="text-sm font-medium">{t('swaps')}</p>
          <StyleItems items={finding.swaps} label={t('swaps')} onPick={onSwap} />
        </div>
      )}
    </li>
  );
}
