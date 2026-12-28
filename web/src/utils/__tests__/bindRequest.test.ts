import { describe, expect, it, vi } from 'vitest';
import { bindDelete, bindList, bindQuery, bindUpdate } from '../bindRequest';

describe('request bindings', () => {
  it('keeps list defaults and lets explicit config override filters', async () => {
    const get = vi.fn();
    const list = bindList<{ page: number }>(get, '/items/');
    await list();
    await list({ page: 1 }, { params: { page: 2 }, timeout: 500 });
    expect(get.mock.calls).toEqual([
      ['/items/', { params: {} }],
      ['/items/', { params: { page: 2 }, timeout: 500 }],
    ]);
  });

  it('preserves query parameters and returns synchronous errors as rejections', async () => {
    const error = new Error('cancelled');
    const get = vi.fn(() => { throw error; });
    await expect(bindQuery(get, '/search/')(undefined)).rejects.toBe(error);
    expect(get).toHaveBeenCalledWith('/search/', { params: undefined });
  });

  it('keeps the resource path, body and delete argument count', async () => {
    const patch = vi.fn();
    const del = vi.fn();
    const body = { enabled: false };
    await bindUpdate(patch, '/items/')(0, body);
    await bindDelete(del, '/items/')('a.b');
    expect(patch.mock.calls).toEqual([['/items/0/', body]]);
    expect(del.mock.calls).toEqual([['/items/a.b/']]);
  });
});
