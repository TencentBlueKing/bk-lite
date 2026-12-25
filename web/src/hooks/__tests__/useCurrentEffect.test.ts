import { StrictMode } from 'react';
import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import useCurrentEffect from '../useCurrentEffect';

describe('useCurrentEffect', () => {
  it('keeps each effect generation separate, even if a dependency returns to its old value', () => {
    const runs: { current: () => boolean; write: (value: number) => number }[] = [];
    const save = vi.fn((value: number) => value + 1);
    const { rerender, unmount } = renderHook(
      (id) => useCurrentEffect(({ isCurrent, guard }) => {
        if (!id) return;
        runs.push({ current: isCurrent, write: guard(save) });
      }, [id]),
      { initialProps: 1 }
    );

    rerender(1);
    expect(runs).toHaveLength(1);
    expect(runs[0].write(3)).toBe(4);
    rerender(0);
    expect(runs[0].current()).toBe(false);
    rerender(1);
    expect(runs[0].write(4)).toBeUndefined();
    expect(runs[1].current()).toBe(true);
    expect(runs[1].write(5)).toBe(6);
    unmount();
    expect(runs[1].current()).toBe(false);
    expect(runs[1].write(6)).toBeUndefined();
    expect(save.mock.calls).toEqual([[3], [5]]);
  });

  it('never revives callbacks from the first StrictMode setup', async () => {
    const events: string[] = [];
    const tasks: Promise<unknown>[] = [];
    const { unmount } = renderHook(() => {
      useCurrentEffect(({ guard }) => {
        const run = tasks.length;
        tasks.push(
          Promise.resolve(run)
            .then(guard((value) => {
              events.push('then-' + value);
              throw new Error('failure-' + value);
            }))
            .catch(guard((error) => { events.push(error.message); }))
            .finally(guard(() => { events.push('finally-' + run); }))
        );
      }, []);
    }, { wrapper: StrictMode });

    await Promise.all(tasks);
    expect(tasks).toHaveLength(2);
    expect(events).toEqual(['then-1', 'failure-1', 'finally-1']);
    unmount();
  });

  it('checks again after each await and skips late success, failure and finally callbacks', async () => {
    const write = vi.fn();
    const tasks: Promise<unknown>[] = [];
    const { unmount } = renderHook(() => {
      useCurrentEffect(({ isCurrent, guard }) => {
        tasks.push(
          Promise.resolve(1).then(guard(write)).finally(guard(write)),
          Promise.reject(new Error('late')).catch(guard(write)).finally(guard(write)),
          (async () => {
            await Promise.resolve();
            if (isCurrent()) write();
          })()
        );
      }, []);
    });
    unmount();
    await Promise.all(tasks);
    expect(write).not.toHaveBeenCalled();
  });
});
