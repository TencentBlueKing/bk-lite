import { describe, expect, it } from 'vitest';

import { relationArrowMarker } from '../relationArrow';

describe('relation arrow marker', () => {
  it('ends the stroke inside the head and scales with the stroke', () => {
    const start = relationArrowMarker('start');
    const end = relationArrowMarker('end');
    expect(start.refX).toBe(5);
    expect(end.refX).toBe(start.refX);
    expect(start.refX).toBeLessThan(6);
    expect(start.refY).toBe(3);
    expect(end.refY).toBe(3);
    expect(start.orient).toBe('auto-start-reverse');
    expect(end.orient).toBe('auto');
    expect(start.markerUnits).toBe('strokeWidth');
    expect(end.markerUnits).toBe('strokeWidth');
  });
});