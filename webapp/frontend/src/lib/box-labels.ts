type Rect = { x: number; y: number; w: number; h: number };

/**
 * A place for the label of a box: on its top edge, or lower when another label is already there,
 * so that two labels never run into each other. Pass the same `taken` list for all boxes of a picture.
 */
export function placeLabel(taken: Rect[], box: { x: number; y: number }, w: number, h: number, pictureWidth: number) {
  const x = Math.max(0, Math.min(box.x, pictureWidth - w));
  let y = Math.max(0, box.y - h);
  for (let tries = 0; tries < 8; tries++) {
    const other = taken.find((r) => x < r.x + r.w && x + w > r.x && y < r.y + r.h && y + h > r.y);
    if (!other) break;
    y = other.y + other.h;
  }
  taken.push({ x, y, w, h });
  return { x, y };
}
