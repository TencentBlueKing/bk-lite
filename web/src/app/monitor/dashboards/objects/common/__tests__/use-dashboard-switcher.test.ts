import { cleanup, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { useDashboardSwitcher } from '../use-dashboard-switcher';

const replace = vi.hoisted(() => vi.fn());
const params = new URLSearchParams('instance_id_keys=db,,host&instance_id=x&screen=1');
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => params
}));

afterEach(cleanup);

it('preserves instance identity and screen mode on transitions and ignores invalid changes', () => {
  const { result } = renderHook(() => useDashboardSwitcher('postgres'));
  const { layout, instanceIdKeys, viewSwitcher } = result.current;
  expect(layout).toBe('category');
  expect(instanceIdKeys).toEqual(['db', 'host']);
  viewSwitcher.onChange('invalid');
  viewSwitcher.onChange(layout);
  expect(replace).not.toHaveBeenCalled();
  viewSwitcher.onChange('dashboard');
  viewSwitcher.onChange('metrics');
  expect(replace.mock.calls).toEqual([
    ['?instance_id_keys=db%2C%2Chost&instance_id=x&screen=1&dash_layout=dashboard', { scroll: false }],
    ['?instance_id_keys=db%2C%2Chost&instance_id=x&screen=1&view=metrics', { scroll: false }]
  ]);
});
