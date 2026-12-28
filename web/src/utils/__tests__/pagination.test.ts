import { describe, expect, it } from 'vitest';
import { createPagination } from '@/utils/pagination';

describe('createPagination', () => {
  it('starts each pagination with the requested size and independent state', () => {
    const first = createPagination(20);
    const second = createPagination(10);

    expect(first).toEqual({ current: 1, total: 0, pageSize: 20 });
    expect(second).toEqual({ current: 1, total: 0, pageSize: 10 });
    expect(first).not.toBe(second);
  });
});
