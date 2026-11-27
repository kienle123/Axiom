/** Crop displayed-page coordinates without guessing where the quotation lies. */
export function sourceCrop(bbox: readonly number[], size: readonly number[]) {
  if (bbox.length !== 4 || size.length !== 2 || ![...bbox, ...size].every(Number.isFinite)) return null;
  const [w, h] = size,
    [x0, y0, x1, y1] = bbox;
  if (w <= 0 || h <= 0 || x1 <= x0 || y1 <= y0 || x0 >= w || y0 >= h || x1 <= 0 || y1 <= 0) return null;
  const x = Math.max(0, x0 - 4),
    y = Math.max(0, y0 - 6);
  const width = Math.min(w, x1 + 4) - x,
    height = Math.min(h, y1 + 10) - y;
  return width > 0 && height > 0 ? { x, y, width, height } : null;
}
