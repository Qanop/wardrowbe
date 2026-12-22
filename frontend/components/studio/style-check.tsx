'use client';

import { CheckCircle2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Finding } from '@/components/style/finding';
import { useStyleCheck, type MirrorFinding, type StyleItem } from '@/lib/hooks/use-style';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';
import type { StudioItem } from '@/lib/studio/editor-state';

interface StyleCheckProps {
  items: StudioItem[];
  occasion: string | null;
  onReplace: (itemId: string, replacement: StudioItem) => void;
}

export function StyleCheck({ items, occasion, onReplace }: StyleCheckProps) {
  const t = useTranslations('style.check');
  const tMirror = useTranslations('style.mirror');
  const typeLabel = useTypeLabel();
  const { data, isPlaceholderData } = useStyleCheck(
    items.map((item) => item.id),
    occasion,
  );

  if (!data || items.length < 2) return null;

  const byId = new Map(items.map((item) => [item.id, item]));
  const checked = data.items.map((id) => byId.get(id));

  const swap = (finding: MirrorFinding, chosen: StyleItem) => {
    const replaced = finding.garments
      .map((index) => checked[index])
      .find((item) => item && ITEM_ROLE[item.type] === ITEM_ROLE[chosen.type]);
    if (!replaced) return;
    onReplace(replaced.id, {
      id: chosen.id,
      type: chosen.type,
      name: chosen.name,
      thumbnail_url: chosen.thumbnail_url,
      primary_color: chosen.primary_color,
    });
  };

  const names = checked.map((item) => (item ? item.name || typeLabel(item.type) : ''));
  const works = data.findings.filter((finding) => finding.tone === 'works');
  const improve = data.findings.filter((finding) => finding.tone === 'improve');

  return (
    <section
      aria-label={t('title')}
      aria-busy={isPlaceholderData}
      className={`mt-6 space-y-3 transition-opacity ${isPlaceholderData ? 'opacity-60' : ''}`}
    >
      <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
        {t('title')}
      </h2>
      {improve.length > 0 ? (
        <ul className="space-y-2">
          {improve.map((finding) => (
            <Finding
              key={finding.code}
              finding={finding}
              garments={names}
              onSwap={(item) => swap(finding, item)}
            />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">{t('noProblems')}</p>
      )}
      {works.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
          {works.map((finding) => (
            <li key={finding.code} className="flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4 text-green-600" aria-hidden="true" />
              {tMirror(`findings.${finding.code}.title`)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
