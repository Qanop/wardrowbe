import type { SheetContent, SheetPiece } from '@/lib/outfits/sheet';

export const SHEET_WIDTH = 1200;
const PADDING = 64;
const INNER = SHEET_WIDTH - 2 * PADDING;
const COLUMNS = 5;
const GAP = 28;
const TILE = (INNER - (COLUMNS - 1) * GAP) / COLUMNS;
const OUTFIT_COLUMNS = 2;
const OUTFIT_GAP = 48;
const OUTFIT_WIDTH = (INNER - OUTFIT_GAP) / OUTFIT_COLUMNS;
const THUMBS_PER_ROW = 5;
const THUMB_GAP = 12;
const THUMB = (OUTFIT_WIDTH - (THUMBS_PER_ROW - 1) * THUMB_GAP) / THUMBS_PER_ROW;

const INK = '#171717';
const MUTED = '#525252';
const LINE = '#e5e5e5';
const LINE_HEIGHT = 1.3;

// Safari on iOS draws nothing on a canvas with more pixels than this.
const MAX_CANVAS_PIXELS = 16_000_000;
const MAX_CANVAS_SIDE = 16_384;

interface TextStyle {
  size: number;
  weight: number;
  color: string;
}

const TITLE: TextStyle = { size: 44, weight: 700, color: INK };
const DESCRIPTION: TextStyle = { size: 22, weight: 400, color: MUTED };
const HEADING: TextStyle = { size: 20, weight: 600, color: INK };
const NAME: TextStyle = { size: 17, weight: 400, color: INK };
const SMALL: TextStyle = { size: 17, weight: 400, color: MUTED };

export type Measure = (text: string, style: TextStyle) => number;

export type SheetMark =
  | { kind: 'text'; text: string; x: number; y: number; style: TextStyle }
  | { kind: 'photo'; piece: SheetPiece; x: number; y: number; size: number };

export function wrapText(
  text: string,
  maxWidth: number,
  maxLines: number,
  width: (text: string) => number,
): string[] {
  const lines: string[] = [];
  let rest = Array.from(text.trim().replace(/\s+/g, ' '));
  while (rest.length > 0) {
    const last = lines.length === maxLines - 1;
    const start = (length: number) => rest.slice(0, length).join('');
    if (width(start(rest.length)) <= maxWidth) return [...lines, start(rest.length)];
    let fit = rest.length - 1;
    while (fit > 1 && width(start(fit) + (last ? '...' : '')) > maxWidth) fit--;
    if (last) return [...lines, `${start(fit).trimEnd()}...`];
    // Chinese and Japanese have no spaces, so without one the line breaks between characters.
    const space = rest.lastIndexOf(' ', fit);
    const end = space > 0 ? space : fit;
    lines.push(start(end));
    rest = rest.slice(rest[end] === ' ' ? end + 1 : end);
  }
  return lines;
}

function inRows<T>(items: T[], span: (item: T) => number, columns: number): T[][] {
  const rows: T[][] = [];
  let used = columns;
  for (const item of items) {
    if (used + span(item) > columns) {
      rows.push([]);
      used = 0;
    }
    rows[rows.length - 1].push(item);
    used += span(item);
  }
  return rows;
}

export function layoutSheet(
  content: SheetContent,
  measure: Measure,
): { marks: SheetMark[]; height: number } {
  const marks: SheetMark[] = [];

  const write = (
    text: string,
    style: TextStyle,
    x: number,
    y: number,
    maxWidth: number,
    maxLines = Infinity,
  ): number => {
    const lines = wrapText(text, maxWidth, maxLines, (part) => measure(part, style));
    lines.forEach((line, index) =>
      marks.push({ kind: 'text', text: line, x, y: y + index * style.size * LINE_HEIGHT, style }),
    );
    return y + lines.length * style.size * LINE_HEIGHT;
  };

  let y = write(content.title, TITLE, PADDING, PADDING, INNER);
  if (content.description) y = write(content.description, DESCRIPTION, PADDING, y + 8, INNER);
  y += 36;

  const span = (group: SheetContent['groups'][number]) => Math.min(group.pieces.length, COLUMNS);
  for (const row of inRows(content.groups, span, COLUMNS)) {
    let column = 0;
    const placed = row.map((group) => {
      const x = PADDING + column * (TILE + GAP);
      const columns = span(group);
      column += columns;
      const bottom = write(group.label, HEADING, x, y, columns * (TILE + GAP) - GAP, 2);
      return { group, x, columns, bottom };
    });
    const top = Math.max(...placed.map(({ bottom }) => bottom)) + 12;
    let rowBottom = top;
    for (const { group, x, columns } of placed) {
      let tileTop = top;
      for (const tiles of inRows(group.pieces, () => 1, columns)) {
        const bottoms = tiles.map((piece, index) => {
          const tileX = x + index * (TILE + GAP);
          marks.push({ kind: 'photo', piece, x: tileX, y: tileTop, size: TILE });
          return write(piece.name, NAME, tileX, tileTop + TILE + 8, TILE, 2);
        });
        tileTop = Math.max(...bottoms) + 20;
      }
      rowBottom = Math.max(rowBottom, tileTop);
    }
    y = rowBottom + 12;
  }

  if (content.outfits.length > 0) {
    y = write(content.outfitsLabel, { ...HEADING, size: 28 }, PADDING, y + 16, INNER) + 20;
    for (const row of inRows(content.outfits, () => 1, OUTFIT_COLUMNS)) {
      const bottoms = row.map((outfit, index) => {
        const x = PADDING + index * (OUTFIT_WIDTH + OUTFIT_GAP);
        const dayBottom = write(outfit.day, HEADING, x, y, OUTFIT_WIDTH, 1);
        let top = write(outfit.title, SMALL, x, dayBottom, OUTFIT_WIDTH, 2) + 10;
        for (const thumbs of inRows(outfit.pieces, () => 1, THUMBS_PER_ROW)) {
          thumbs.forEach((piece, position) =>
            marks.push({
              kind: 'photo',
              piece,
              x: x + position * (THUMB + THUMB_GAP),
              y: top,
              size: THUMB,
            }),
          );
          top += THUMB + THUMB_GAP;
        }
        return top;
      });
      y = Math.max(...bottoms) + 24;
    }
  }

  return { marks, height: Math.ceil(y + PADDING - 24) };
}

export function exportScale(width: number, height: number): number {
  return Math.min(2, Math.sqrt(MAX_CANVAS_PIXELS / (width * height)), MAX_CANVAS_SIDE / height);
}

function loadPhoto(url: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    const image = new window.Image();
    image.onload = () => resolve(image);
    image.onerror = () => resolve(null);
    image.src = url;
  });
}

function drawPhoto(
  context: CanvasRenderingContext2D,
  image: HTMLImageElement | null | undefined,
  { piece, x, y, size }: Extract<SheetMark, { kind: 'photo' }>,
  setFont: (style: TextStyle) => void,
) {
  if (image) {
    const fit = Math.min(size / image.naturalWidth, size / image.naturalHeight);
    const width = image.naturalWidth * fit;
    const height = image.naturalHeight * fit;
    context.drawImage(image, x + (size - width) / 2, y + (size - height) / 2, width, height);
  } else {
    const style = { ...SMALL, size: 14 };
    setFont(style);
    wrapText(piece.name, size - 16, 3, (part) => context.measureText(part).width).forEach(
      (line, index) => context.fillText(line, x + 8, y + 8 + index * style.size * LINE_HEIGHT),
    );
  }
  context.strokeStyle = LINE;
  context.strokeRect(x, y, size, size);
}

/** The photos come from the app's own origin (app/api/v1 proxies them), so drawing them does
 *  not taint the canvas and it can still be exported. */
export async function renderSheet(
  content: SheetContent,
): Promise<{ png: Blob; missingPhotos: number }> {
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('2d');
  if (!context) throw new Error('No 2D canvas');
  await document.fonts?.ready;

  const family = getComputedStyle(document.body).fontFamily || 'sans-serif';
  const setFont = ({ size, weight, color }: TextStyle) => {
    context.font = `${weight} ${size}px ${family}`;
    context.fillStyle = color;
  };
  const { marks, height } = layoutSheet(content, (text, style) => {
    setFont(style);
    return context.measureText(text).width;
  });

  const pieces = content.groups.flatMap((group) => group.pieces);
  const photos = new Map(
    await Promise.all(
      pieces.map(async ({ id, photo }) => [id, photo ? await loadPhoto(photo) : null] as const),
    ),
  );

  const scale = exportScale(SHEET_WIDTH, height);
  canvas.width = Math.floor(SHEET_WIDTH * scale);
  canvas.height = Math.floor(height * scale);
  context.scale(scale, scale);
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, SHEET_WIDTH, height);
  context.textBaseline = 'top';
  for (const mark of marks) {
    if (mark.kind === 'photo') {
      drawPhoto(context, photos.get(mark.piece.id), mark, setFont);
    } else {
      setFont(mark.style);
      context.fillText(mark.text, mark.x, mark.y);
    }
  }

  const png = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'));
  if (!png) throw new Error('The canvas could not be encoded');
  return {
    png,
    missingPhotos: pieces.filter(({ id, photo }) => photo && !photos.get(id)).length,
  };
}
