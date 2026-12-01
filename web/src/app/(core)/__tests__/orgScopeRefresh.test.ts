import { describe, expect, it } from 'vitest';

import { moduleRootPath } from '@/app/(core)/orgScopeRefresh';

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
