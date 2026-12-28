import type { Pagination } from '@/types';

export function createPagination(pageSize: number): Pagination {
  return { current: 1, total: 0, pageSize };
}
