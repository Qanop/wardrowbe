'use client';

import { useId, useState, type FormEvent } from 'react';
import { Plus, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import type { SheetPiece } from '@/lib/outfits/sheet';
import type { PackingExtra } from '@/lib/outfits/sheet-storage';
import { cn } from '@/lib/utils';

interface PackingListProps {
  pieces: SheetPiece[];
  packed: string[];
  extras: PackingExtra[];
  onChange: (change: { packed?: string[]; extras?: PackingExtra[] }) => void;
}

interface LineProps {
  label: string;
  packed: boolean;
  onToggle: () => void;
  onRemove?: () => void;
}

function Line({ label, packed, onToggle, onRemove }: LineProps) {
  const t = useTranslations('sheet.packing');
  const id = useId();

  return (
    <li className="flex min-h-10 break-inside-avoid items-center gap-3 print:min-h-8">
      <Checkbox id={id} checked={packed} onCheckedChange={onToggle} />
      <label
        htmlFor={id}
        className={cn(
          'min-w-0 flex-1 cursor-pointer break-words text-sm',
          packed && 'text-muted-foreground line-through',
        )}
      >
        {label}
      </label>
      {onRemove && (
        <Button
          variant="ghost"
          size="icon"
          className="print:hidden"
          aria-label={t('remove', { name: label })}
          onClick={onRemove}
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </Button>
      )}
    </li>
  );
}

export function PackingList({ pieces, packed, extras, onChange }: PackingListProps) {
  const t = useTranslations('sheet.packing');
  const tc = useTranslations('common');
  const [text, setText] = useState('');
  const isPacked = new Set(packed);
  const total = pieces.length + extras.length;
  const done =
    pieces.filter(({ id }) => isPacked.has(id)).length +
    extras.filter((extra) => extra.packed).length;

  const add = (event: FormEvent) => {
    event.preventDefault();
    const line = text.trim();
    if (line && !extras.some((extra) => extra.text === line)) {
      onChange({ extras: [...extras, { text: line, packed: false }] });
    }
    setText('');
  };

  return (
    <section className="space-y-4 rounded-lg border bg-card p-4 sm:p-8 print:break-before-page print:border-0 print:p-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">{t('title')}</h2>
          {total > 0 && (
            <p className="text-sm text-muted-foreground print:hidden" aria-live="polite">
              {t('progress', { done, total })}
            </p>
          )}
        </div>
        {done > 0 && (
          <Button
            variant="outline"
            size="sm"
            className="print:hidden"
            onClick={() =>
              onChange({ packed: [], extras: extras.map((extra) => ({ ...extra, packed: false })) })
            }
          >
            {t('clear')}
          </Button>
        )}
      </div>

      {total > 0 && (
        <ul className="gap-x-8 sm:columns-2 print:columns-2">
          {pieces.map(({ id, name }) => (
            <Line
              key={id}
              label={name}
              packed={isPacked.has(id)}
              onToggle={() =>
                onChange({
                  packed: isPacked.has(id) ? packed.filter((other) => other !== id) : [...packed, id],
                })
              }
            />
          ))}
          {extras.map((extra) => (
            <Line
              key={`extra-${extra.text}`}
              label={extra.text}
              packed={extra.packed}
              onToggle={() =>
                onChange({
                  extras: extras.map((other) =>
                    other === extra ? { ...extra, packed: !extra.packed } : other,
                  ),
                })
              }
              onRemove={() => onChange({ extras: extras.filter((other) => other !== extra) })}
            />
          ))}
        </ul>
      )}

      <form onSubmit={add} className="flex max-w-md gap-2 print:hidden">
        <Input
          value={text}
          onChange={(event) => setText(event.target.value)}
          aria-label={t('extra')}
          placeholder={t('extraExample')}
          maxLength={80}
        />
        <Button type="submit" variant="outline" disabled={!text.trim()}>
          <Plus className="mr-2 h-4 w-4" aria-hidden="true" />
          {tc('add')}
        </Button>
      </form>
    </section>
  );
}
