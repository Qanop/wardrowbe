'use client';

import Image from 'next/image';
import Link from 'next/link';
import { Shirt } from 'lucide-react';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { StyleItem } from '@/lib/hooks/use-style';

/** Thumbnails that open the item, wrapping onto as many rows as they need. */
export function StyleItems({ items, label }: {
  items: Pick<StyleItem, 'id' | 'name' | 'type' | 'thumbnail_url'>[];
  label: string;
}) {
  const typeLabel = useTypeLabel();

  return (
    <ul aria-label={label} className="flex flex-wrap gap-3">
      {items.map((item) => {
        const title = item.name || typeLabel(item.type);
        return (
          <li key={item.id} className="w-20">
            <Link
              href={`/dashboard/wardrobe?item=${item.id}`}
              className="block space-y-1 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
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
              <span className="block truncate text-xs text-muted-foreground">{title}</span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
