/** Runs inside the shop's page, so it can use nothing from outside this function. */
export function findPhotos() {
  const MIN_SIZE = 180;
  const found = new Map();
  for (const image of document.images) {
    const url = image.currentSrc || image.src;
    const { width, height } = image.getBoundingClientRect();
    if (!/^(https?:|data:image\/)/.test(url) || /\.svg(\?|$)|^data:image\/svg/.test(url)) continue;
    if (Math.min(width, height) < MIN_SIZE || image.naturalWidth < MIN_SIZE) continue;
    found.set(url, Math.max(found.get(url) ?? 0, width * height));
  }
  // The photo the shop shows when the page is shared is nearly always the product.
  const shared = document.querySelector('meta[property="og:image"]')?.content;
  if (shared && found.size === 0) {
    try {
      found.set(new URL(shared, location.href).href, 0);
    } catch {
      // Not an address.
    }
  }
  return [...found].sort((a, b) => b[1] - a[1]).slice(0, 12).map(([url]) => url);
}
