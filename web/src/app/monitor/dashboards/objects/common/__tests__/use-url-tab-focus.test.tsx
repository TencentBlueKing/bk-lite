import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useUrlTabFocus } from '../use-url-tab-focus';

const replace = vi.fn();
let searchParams: URLSearchParams;
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => searchParams
}));

describe('URL tab and focus navigation', () => {
  it('keeps query order, replaces without scroll, clears focus, and follows URL changes', () => {
    const resolveTab = (requested: string | null) => requested === 'details' ? 'details' as const : 'overview' as const;
    searchParams = new URLSearchParams('instance=1&focus=old&other=2');
    const { result, rerender } = renderHook(() => useUrlTabFocus('dbTab', resolveTab));
    expect(result.current.tab).toBe('overview');

    act(() => result.current.selectTab('details', 'cpu'));
    expect(result.current.tab).toBe('details');
    expect(replace).toHaveBeenLastCalledWith('?instance=1&focus=cpu&other=2&dbTab=details', { scroll: false });

    act(() => result.current.selectTab('overview'));
    expect(replace).toHaveBeenLastCalledWith('?instance=1&other=2&dbTab=overview', { scroll: false });

    searchParams = new URLSearchParams('dbTab=details&focus=cpu');
    rerender();
    expect(result.current.tab).toBe('details');
  });
});
