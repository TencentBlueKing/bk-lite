import { describe, expect, it } from 'vitest';
import { orgKindChipClass, orgKindOf } from '../userDrawerVisual';

describe('org kind chips', () => {
  it('keeps the three organization kinds on different colors', () => {
    expect(orgKindOf(null, false)).toBe('normal');
    expect(orgKindOf(undefined, true)).toBe('virtual');
    expect(orgKindOf(4, false)).toBe('synced');

    const normal = orgKindChipClass('normal');
    const virtual = orgKindChipClass('virtual');
    const synced = orgKindChipClass('synced');
    expect(normal).not.toBe(virtual);
    expect(virtual).not.toBe(synced);
    expect(normal).toContain('--color-fill-4');
    expect(normal).toContain('--color-text-2');
    expect(virtual).toContain('--color-category-virtual');
    expect(virtual).not.toContain('--color-count');
    expect(synced).toContain('--color-primary');
    expect(synced).not.toContain('--color-warning');
  });
});
