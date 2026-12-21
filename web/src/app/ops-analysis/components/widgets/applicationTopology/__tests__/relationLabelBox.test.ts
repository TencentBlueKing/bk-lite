import { describe, expect, it } from 'vitest';

import {
  measuredRelationLabelBox,
  paintedRelationLabel,
  relationLabelBox,
} from '../relationLabelBox';

describe('relation label hole', () => {
  const mid = { x: 120, y: 40 };

  it('covers the full painted line, not only the longest fragment', () => {
    const single = relationLabelBox('connect →', mid, 14);
    const both = relationLabelBox('connect →\nconnect ←', mid, 14);

    expect(paintedRelationLabel('connect →\nconnect ←')).toBe('connect → connect ←');
    expect(both.width).toBeGreaterThan(single.width * 1.5);
    expect(both.height).toBe(14 + 8);
    expect(both.x + both.width / 2).toBe(mid.x);
    expect(both.y + both.height / 2).toBe(mid.y);
  });

  it('grows with the font size', () => {
    const small = relationLabelBox('connect → connect ←', mid, 14);
    const large = relationLabelBox('connect → connect ←', mid, 16);
    expect(large.width).toBeGreaterThan(small.width);
    expect(large.height).toBeGreaterThan(small.height);
  });

  it('pads the measured glyph box', () => {
    const padded = measuredRelationLabelBox({ x: 10, y: 20, width: 80, height: 14 });
    expect(padded).toEqual({ x: 4, y: 16, width: 92, height: 22 });
  });
});
