'use client';

import { type PointerEvent, useState } from 'react';
import Image from 'next/image';
import { cn } from '@/lib/utils';

const ZOOM = 3;

/** Whether and where photos are zoomed in. Several photos can share it, to show the same spot. */
export function useZoom() {
  const [zoomed, setZoomed] = useState(false);
  const [spot, setSpot] = useState('50% 50%');

  const look = (event: PointerEvent<HTMLElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - box.left) / box.width) * 100;
    const y = ((event.clientY - box.top) / box.height) * 100;
    setSpot(`${Math.min(100, Math.max(0, x))}% ${Math.min(100, Math.max(0, y))}%`);
  };

  return { zoomed, setZoomed, spot, look };
}

/** Fills the room it gets. A click zooms in, moving the pointer then looks around. */
export function ZoomablePhoto({ url, label, zoom, className }: {
  url: string;
  label: string;
  zoom: ReturnType<typeof useZoom>;
  className?: string;
}) {
  const { zoomed, setZoomed, spot, look } = zoom;

  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={zoomed}
      className={cn(
        'relative min-h-0 flex-1 overflow-hidden rounded-lg',
        zoomed ? 'cursor-zoom-out touch-none' : 'cursor-zoom-in',
        className
      )}
      onPointerDown={look}
      onPointerMove={zoomed ? look : undefined}
      onClick={() => setZoomed(!zoomed)}
    >
      <Image
        src={url}
        alt=""
        fill
        draggable={false}
        className="object-contain"
        // The full size, so that zooming in shows the weave and not the scaling.
        sizes="2400px"
        style={zoomed ? { transform: `scale(${ZOOM})`, transformOrigin: spot } : undefined}
      />
    </button>
  );
}
