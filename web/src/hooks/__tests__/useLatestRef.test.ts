import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import useLatestRef from '../useLatestRef';

describe('useLatestRef', () => {
  it('keeps the ref identity and exposes the latest value during render', () => {
    const seen: Array<{ current: number }> = [];
    const { result, rerender } = renderHook(({ value }) => {
      const ref = useLatestRef(value);
      seen.push(ref);
      return { ref, current: ref.current };
    }, { initialProps: { value: 1 } });

    expect(result.current.current).toBe(1);
    rerender({ value: 2 });
    expect(result.current.current).toBe(2);
    expect(result.current.ref).toBe(seen[0]);
    expect(seen[0].current).toBe(2);
  });
});
