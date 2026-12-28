'use client';

import { useEffect, useRef } from 'react';

const depth = () => (window.history.state?.overlay as number | undefined) ?? 0;

// Windows that close together leave with one step: browsers drop a second one asked for meanwhile.
let steps = 0;
function stepBack() {
  steps += 1;
  if (steps > 1) return;
  setTimeout(() => {
    window.history.go(-steps);
    steps = 0;
  });
}

/**
 * The Back button closes this window instead of leaving the page. An open window has its own entry
 * in the history, with its depth, so that of several windows only the top one closes.
 */
export function useBackCloses(open: boolean, onClose: () => void) {
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });

  useEffect(() => {
    if (!open) return;
    let own = 0;
    // Later, because React's strict mode opens everything twice.
    const timer = setTimeout(() => {
      own = depth() + 1;
      window.history.pushState({ overlay: own }, '');
    });
    const onBack = () => {
      if (!own || depth() >= own) return;
      own = 0;
      close.current();
    };
    window.addEventListener('popstate', onBack);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('popstate', onBack);
      // Closed in another way: its entry goes as well, unless a link already led elsewhere.
      if (own && depth() >= own) stepBack();
    };
  }, [open]);
}
