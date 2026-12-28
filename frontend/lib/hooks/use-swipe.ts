'use client';

import { type TouchEvent, useRef } from 'react';

const MIN_DISTANCE = 60;
const MAX_DURATION_MS = 700;

/** Something in between that scrolls sideways itself, such as a row of small photos. */
function scrollsSideways(target: Element, until: Element): boolean {
  for (let el: Element | null = target; el && el !== until; el = el.parentElement) {
    if (el.scrollWidth > el.clientWidth && /auto|scroll/.test(getComputedStyle(el).overflowX)) {
      return true;
    }
  }
  return false;
}

/** A quick, mostly horizontal move of one finger. Spread the result on the element to swipe on. */
export function useSwipe({ onLeft, onRight }: { onLeft?: () => void; onRight?: () => void }) {
  const start = useRef<{ x: number; y: number; at: number } | null>(null);
  return {
    onTouchStart: (event: TouchEvent<HTMLElement>) => {
      const target = event.target as Element;
      const usable =
        event.touches.length === 1 &&
        // React also reports what happens in the windows opened from here.
        event.currentTarget.contains(target) &&
        !target.closest('input, textarea, select, [role="slider"]') &&
        !scrollsSideways(target, event.currentTarget) &&
        // In a page that is zoomed in, the finger moves the page.
        (window.visualViewport?.scale ?? 1) <= 1.01;
      const { clientX: x, clientY: y } = event.touches[0];
      start.current = usable ? { x, y, at: event.timeStamp } : null;
    },
    onTouchCancel: () => {
      start.current = null;
    },
    onTouchEnd: (event: TouchEvent<HTMLElement>) => {
      const from = start.current;
      start.current = null;
      if (!from || event.timeStamp - from.at > MAX_DURATION_MS) return;
      const dx = event.changedTouches[0].clientX - from.x;
      const dy = event.changedTouches[0].clientY - from.y;
      if (Math.abs(dx) < MIN_DISTANCE || Math.abs(dx) < 2 * Math.abs(dy)) return;
      (dx < 0 ? onLeft : onRight)?.();
    },
  };
}
