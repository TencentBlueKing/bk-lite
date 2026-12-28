import { describe, expect, it } from 'vitest';
import { ObjectItem } from '@/app/monitor/types';
import { showInstName } from '@/app/monitor/utils/common';

const object = (level: 'base' | 'derivative'): ObjectItem =>
  ({
    id: 1,
    name: 'DataStorage',
    level,
    type: 'VMWare',
    description: '',
    is_visible: true,
    parent: level === 'derivative' ? 2 : null
  }) as ObjectItem;

describe('showInstName', () => {
  it('shows a real derivative instance name instead of the resource id', () => {
    expect(
      showInstName(object('derivative'), {
        instance_name: 'san-primary',
        instance_id: "('p398vcA', '6242aaaa')",
        instance_id_values: ['p398vcA', '6242aaaa']
      })
    ).toBe('san-primary');
  });

  it('falls back to the identity segment when the stored name is the auto-joined id', () => {
    expect(
      showInstName(object('derivative'), {
        instance_name: 'cluster-a__orders-7f9',
        instance_id: "('cluster-a', 'orders-7f9')",
        instance_id_values: ['cluster-a', 'orders-7f9']
      })
    ).toBe('orders-7f9');
  });

  it('keeps a base object name even when it matches the identity', () => {
    expect(
      showInstName(object('base'), {
        instance_name: 'p398host',
        instance_id: 'p398host',
        instance_id_values: ['p398host']
      })
    ).toBe('p398host');
  });
});
