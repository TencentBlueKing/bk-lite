import { describe, expect, it } from 'vitest';

import { ancestorKeys, moduleRootPath } from '@/app/(core)/orgScopeRefresh';
import type { Group } from '@/types/index';

describe('moduleRootPath', () => {
  it('returns null for a two-segment route', () => {
    expect(moduleRootPath('/alarm/alarms')).toBeNull();
  });

  it('returns the first two segments of a deeper route', () => {
    expect(moduleRootPath('/system-manager/settings/audit-log')).toBe('/system-manager/settings');
  });

  it('returns null for a one-segment route', () => {
    expect(moduleRootPath('/alarm')).toBeNull();
  });
});

describe('ancestorKeys', () => {
  const tree: Group[] = [
    {
      id: 'root',
      name: 'root',
      subGroups: [
        {
          id: 'child',
          name: 'child',
          subGroups: [{ id: 'leaf', name: 'leaf' }],
        },
      ],
    },
  ];

  it('returns only the ancestors of the selected org', () => {
    expect(ancestorKeys(tree, 'leaf')).toEqual(['root', 'child']);
    expect(ancestorKeys(tree, 'root')).toEqual([]);
    expect(ancestorKeys(tree, 'missing')).toEqual([]);
  });
});
