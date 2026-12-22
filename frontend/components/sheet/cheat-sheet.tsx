'use client';

import Image from 'next/image';
import { Shirt } from 'lucide-react';
import type { SheetContent, SheetPiece } from '@/lib/outfits/sheet';
import { cn } from '@/lib/utils';

function Photo({ piece, alt, className }: { piece: SheetPiece; alt: string; className: string }) {
  return (
    <div
      className={cn(
        'relative flex items-center justify-center overflow-hidden border border-neutral-200 bg-white',
        className,
      )}
    >
      {piece.photo ? (
        // Eager, because a photo that has not been scrolled into view would print as a blank.
        <Image
          src={piece.photo}
          alt={alt}
          fill
          loading="eager"
          className="object-contain"
          sizes="128px"
        />
      ) : (
        <Shirt
          className="h-1/3 w-1/3 text-neutral-400"
          role={alt ? 'img' : undefined}
          aria-label={alt || undefined}
          aria-hidden={!alt}
        />
      )}
    </div>
  );
}

/** Always dark on white, also in dark mode: it is a picture of what gets printed and saved. */
export function CheatSheet({ content }: { content: SheetContent }) {
  return (
    <article
      aria-label={content.title}
      className="space-y-6 rounded-lg border border-neutral-200 bg-white p-4 text-neutral-900 sm:p-8 print:rounded-none print:border-0 print:p-0"
    >
      <header className="space-y-1">
        <h2 className="break-words text-2xl font-bold sm:text-3xl">{content.title}</h2>
        {content.description && (
          <p className="break-words text-neutral-600">{content.description}</p>
        )}
      </header>

      <div className="flex flex-wrap gap-x-8 gap-y-6">
        {content.groups.map((group) => (
          <section key={group.label} className="max-w-full space-y-2">
            <h3 className="break-after-avoid font-semibold">{group.label}</h3>
            <ul className="flex flex-wrap gap-3">
              {group.pieces.map((piece) => (
                <li key={piece.id} className="w-24 break-inside-avoid space-y-1 sm:w-32 print:w-28">
                  <Photo piece={piece} alt="" className="aspect-square w-full" />
                  <p className="line-clamp-2 break-words text-xs sm:text-sm">{piece.name}</p>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

      {content.outfits.length > 0 && (
        <section className="space-y-4">
          <h3 className="break-after-avoid text-lg font-semibold">{content.outfitsLabel}</h3>
          <ul className="grid gap-x-8 gap-y-6 sm:grid-cols-2 print:grid-cols-2">
            {content.outfits.map((outfit) => (
              <li key={outfit.id} className="min-w-0 break-inside-avoid space-y-2">
                <div>
                  <p className="font-semibold">{outfit.day}</p>
                  <p className="line-clamp-2 break-words text-sm text-neutral-600">
                    {outfit.title}
                  </p>
                </div>
                <ul className="flex flex-wrap gap-2">
                  {outfit.pieces.map((piece) => (
                    <li key={piece.id}>
                      <Photo piece={piece} alt={piece.name} className="h-14 w-14 sm:h-16 sm:w-16" />
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
