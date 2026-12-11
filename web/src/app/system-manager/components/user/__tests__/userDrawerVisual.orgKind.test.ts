import { describe, expect, it } from 'vitest';
import { orgKindChipClass, orgKindOf, orgTransferListHeight } from '../userDrawerVisual';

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
    expect(normal).toContain('--color-fill-2');
    expect(virtual).toContain('--color-count');
    expect(virtual).not.toContain('--color-primary');
    expect(synced).toContain('--color-warning');
  });

  it('fills the organization list down to a floor', () => {
    expect(orgTransferListHeight(1200)).toBe(960);
    expect(orgTransferListHeight(400)).toBe(280);
  });
});
