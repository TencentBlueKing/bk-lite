export const RELATION_LABEL_PAD_X = 6;
export const RELATION_LABEL_PAD_Y = 4;

export interface RelationLabelBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** SVG `<text>` paints newlines as spaces, so the hole follows that one line. */
export function paintedRelationLabel(label: string): string {
  return label
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .join(' ');
}

export function estimateRelationLabelWidth(text: string, fontSize: number): number {
  let width = 0;
  for (const char of text) {
    const code = char.codePointAt(0) ?? 0;
    width += fontSize * (code > 0xff ? 1 : 0.62);
  }
  return width;
}

export function relationLabelBox(
  label: string,
  mid: { x: number; y: number },
  fontSize: number,
): RelationLabelBox {
  const painted = paintedRelationLabel(label);
  const width = Math.max(
    fontSize,
    estimateRelationLabelWidth(painted, fontSize) + RELATION_LABEL_PAD_X * 2,
  );
  const height = fontSize + RELATION_LABEL_PAD_Y * 2;
  return {
    x: mid.x - width / 2,
    y: mid.y - height / 2,
    width,
    height,
  };
}

/** Pad the browser's glyph box so the stroke stays off the letter edges. */
export function measuredRelationLabelBox(box: {
  x: number;
  y: number;
  width: number;
  height: number;
}): RelationLabelBox {
  return {
    x: box.x - RELATION_LABEL_PAD_X,
    y: box.y - RELATION_LABEL_PAD_Y,
    width: box.width + RELATION_LABEL_PAD_X * 2,
    height: box.height + RELATION_LABEL_PAD_Y * 2,
  };
}

export function relationLabelBoxesEqual(
  left: Record<string, RelationLabelBox>,
  right: Record<string, RelationLabelBox>,
): boolean {
  const leftKeys = Object.keys(left);
  if (leftKeys.length !== Object.keys(right).length) return false;
  return leftKeys.every((key) => {
    const a = left[key];
    const b = right[key];
    return !!b
      && Math.abs(a.x - b.x) < 0.5
      && Math.abs(a.y - b.y) < 0.5
      && Math.abs(a.width - b.width) < 0.5
      && Math.abs(a.height - b.height) < 0.5;
  });
}
