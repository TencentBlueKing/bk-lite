import { describe, expect, it } from 'vitest';
import { resolveTaskDetailUrlEffect } from '../taskDetailUrl';

const base = {
  categoryReady: true,
  urlTaskId: null as string | null,
  previousUrlTaskId: null as string | null,
  detailVisible: false,
  currentTaskId: null as string | null,
  closing: false,
};

describe('resolveTaskDetailUrlEffect', () => {
  it('keeps a drawer opened from the list when the url has no task', () => {
    expect(resolveTaskDetailUrlEffect({
      ...base,
      detailVisible: true,
      currentTaskId: '57',
    })).toEqual({ type: 'idle' });
  });

  it('opens the task named in the url', () => {
    expect(resolveTaskDetailUrlEffect({
      ...base,
      urlTaskId: '57',
    })).toEqual({ type: 'open', taskId: '57' });
  });

  it('does not fetch again when a drawer is already open', () => {
    expect(resolveTaskDetailUrlEffect({
      ...base,
      urlTaskId: '57',
      detailVisible: true,
      currentTaskId: '56',
    })).toEqual({ type: 'idle' });
  });

  it('closes when the url task is removed', () => {
    expect(resolveTaskDetailUrlEffect({
      ...base,
      previousUrlTaskId: '57',
      detailVisible: true,
      currentTaskId: '57',
    })).toEqual({ type: 'close' });
  });

  it('waits until the catalog is ready and ignores a close already in progress', () => {
    expect(resolveTaskDetailUrlEffect({
      ...base,
      categoryReady: false,
      urlTaskId: '57',
    })).toEqual({ type: 'idle' });
    expect(resolveTaskDetailUrlEffect({
      ...base,
      urlTaskId: '57',
      closing: true,
    })).toEqual({ type: 'idle' });
  });
});
