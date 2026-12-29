'use client';

import Image from 'next/image';
import Link from 'next/link';
import { Shirt } from 'lucide-react';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { StyleItem } from '@/lib/hooks/use-style';
import { cn } from '@/lib/utils';

type ShownItem = Pick<StyleItem, 'id' | 'name' | 'type' | 'thumbnail_url'>;

interface StyleItemsProps<T extends ShownItem> {
  items: T[];
  label: string;
  onPick?: (item: T) => void;
  /** One below the other, to go beside a picture. */
  column?: boolean;
}

const TILE =
  'block w-full space-y-1 rounded-lg text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

/** Thumbnails that open the item, or call `onPick`, wrapping onto as many rows as they need. */
export function StyleItems<T extends ShownItem>({ items, label, onPick, column }: StyleItemsProps<T>) {
  const typeLabel = useTypeLabel();

  return (
    <ul aria-label={label} className={cn('flex gap-3', column ? 'flex-col' : 'flex-wrap')}>
      {items.map((item) => {
        const tile = (
          <>
            <span className="relative flex h-20 w-20 items-center justify-center overflow-hidden rounded-lg border bg-muted">
              {item.thumbnail_url ? (
                <Image
                  src={item.thumbnail_url}
                  alt=""
                  fill
                  className="object-cover"
                  sizes="80px"
                />
              ) : (
                <Shirt className="h-6 w-6 text-muted-foreground" aria-hidden="true" />
              )}
            </span>
            <span className="block truncate text-xs text-muted-foreground">
              {item.name || typeLabel(item.type)}
            </span>
          </>
        );
        return (
          <li key={item.id} className="w-20">
            {onPick ? (
              <button type="button" className={TILE} onClick={() => onPick(item)}>
                {tile}
              </button>
            ) : (
              <Link href={`/dashboard/wardrobe?item=${item.id}`} className={TILE}>
                {tile}
              </Link>
            )}
          </li>
        );
      })}
    </ul>
  );
}
